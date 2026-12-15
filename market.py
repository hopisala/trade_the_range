"""Daily cross-sections and optional quote snapshots. Dates are in Shanghai time."""
import csv
import io
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

CACHE = Path(__file__).resolve().parent / ".cache"
CONFIG = Path(__file__).resolve().parent / "config.json"
CACHE_LOCK = threading.Lock()
log = logging.getLogger(__name__)
BASE = "https://money-tree.eyunzhu.com"
SHANGHAI = timezone(timedelta(hours=8))
BOARDS = {"sh": "沪市主板", "sz": "深市主板", "gem": "创业板", "star": "科创板", "bj": "北交所"}


def board(symbol):
    code, _, exchange = symbol.partition(".")
    if len(code) != 6 or not code.isdigit():
        return None
    if exchange == "SH":
        if code.startswith("60"):
            return "sh"
        if code.startswith(("688", "689")):
            return "star"
    if exchange == "SZ":
        if code.startswith("00"):
            return "sz"
        if code.startswith("30"):
            return "gem"
    if exchange == "BJ" and code.startswith(("92", "8", "4")):
        return "bj"
    return None


def write_file(path, content):
    temp = path.with_suffix(".part")
    temp.write_bytes(content)
    temp.replace(path)


def cleanup_daily_cache(active_days):
    """Retain the newest trading dates and never evict the published scan window."""
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))["cache"]
        if config["auto_cleanup"] is False:
            return 0
        keep = config["retention_days"]
        if config["auto_cleanup"] is not True or type(keep) is not int or keep < 1:
            raise ValueError("auto_cleanup 应为布尔值，retention_days 应为正整数")
        if CACHE.resolve() != CACHE:
            raise ValueError("缓存目录指向其他路径")
        files = []
        for path in CACHE.glob("????????.csv"):
            if not path.stem.isascii() or not path.stem.isdigit() or path.is_symlink() or not path.is_file():
                continue
            try:
                datetime.strptime(path.stem, "%Y%m%d")
            except ValueError:
                continue
            # A date-shaped filename alone is insufficient evidence of a downloaded file.
            with path.open("rb") as stream:
                header = stream.readline(512).removeprefix(b"\xef\xbb\xbf")
                if header.startswith(b"symbol,trade_date,open,high,low,close,pre_close,"):
                    files.append(path)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        log.warning("已跳过日线清理：%s", exc)
        return 0

    removed = 0
    active = set(active_days)
    for path in sorted(files, key=lambda p: p.stem, reverse=True)[keep:]:
        if path.stem in active:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            log.warning("暂时无法清理 %s：%s", path.name, exc)
    return removed


def publish_market(bundle):
    with CACHE_LOCK:
        write_file(CACHE / "latest.json", json.dumps(bundle, ensure_ascii=False).encode())
        return cleanup_daily_cache(bundle["days"])


def daily(session, day, progress):
    path = CACHE / (day + ".csv")
    if not path.exists():
        time.sleep(12.5)
        url = f"{BASE}/daily_kline/date/{day}.csv"
        response = session.get(url, timeout=15)
        if response.status_code == 429:
            progress("免费日线请求受限，稍候重试 · " + day)
            time.sleep(max(62, int(response.headers.get("Retry-After", 0))))
            response = session.get(url, timeout=15)
        if response.status_code == 404:
            return False
        response.raise_for_status()
        data = response.content
        if (b"pre_close" not in data[:150] or data.count(b"\n") < 4000
                or ("," + day + ",").encode() not in data[:400]):
            raise ValueError(f"{day} 日线文件不完整")
        write_file(path, data)
    return True


def read_day(day):
    with (CACHE / (day + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if board(row["symbol"]) and row["trade_date"] == day and float(row["vol"] or 0) > 0:
                yield row["symbol"], [day, *[float(row[k]) for k in ("open", "high", "low", "close", "pre_close")]]


def parse_quotes(content, day):
    for line in content.decode("gb18030", errors="replace").splitlines():
        key, _, text = line.partition('="')
        fields = text.rstrip('";').split("~")
        if len(fields) < 49 or not fields[30].startswith(day) or len(fields[30]) != 14:
            continue
        try:
            symbol = fields[2] + "." + key[2:4].upper()
            if not board(symbol) or not fields[30].isdigit() or float(fields[6]) <= 0:
                continue
            prices = [float(fields[i]) for i in (5, 33, 34, 3, 4)]
            if min(prices) > 0:
                yield symbol, [day, *prices, fields[30][8:], float(fields[47] or 0), float(fields[48] or 0)]
        except ValueError:
            continue


def refresh(n, boards, progress):
    CACHE.mkdir(exist_ok=True)
    now = datetime.now(SHANGHAI)
    today = now.strftime("%Y%m%d")
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(total=2, backoff_factor=0.7,
                                                           status_forcelist=[502, 503, 504])))
    progress("正在更新 A 股名单")
    resp = session.get(BASE + "/stocks/stocks_list.csv", timeout=15)
    resp.raise_for_status()
    names = {r["symbol"]: r["name"] for r in csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))
             if board(r["symbol"]) and r["list_status"] == "L"}
    if len(names) < 4000:
        raise ValueError("股票名单不完整")
    days = []
    previous = load_market()
    if previous:
        n = max(n, len(previous["days"]) - 1)
    for i in range(n * 2 + 30):
        date = now.date() - timedelta(days=i)
        if date.weekday() >= 5 or (not i and now.hour < 15):
            continue
        day = date.strftime("%Y%m%d")
        progress(f"同步历史日线 {len(days)} / {n+1} · {day}")
        if daily(session, day, progress):
            days.append(day)
        if len(days) == n + 1:
            break
    if len(days) < n + 1:
        raise ValueError("历史行情天数不足，请稍后重试")
    snapshot = {}
    requested = [s for s in names if board(s) in boards]
    warnings = []
    if days[0] < today and now.weekday() < 5 and now.strftime("%H%M") >= "0930":
        failed = 0
        for i in range(0, len(requested), 80):
            progress(f"同步今日行情 {i} / {len(requested)}")
            query = ",".join(s[-2:].lower() + s[:6] for s in requested[i:i+80])
            try:
                resp = session.get("https://qt.gtimg.cn/q=" + query, timeout=8)
                resp.raise_for_status()
                batch = dict(parse_quotes(resp.content, today))
                snapshot.update(batch)
                if not batch and not snapshot and i >= 160:
                    break
            except requests.RequestException:
                failed += 1
                if not snapshot and i >= 160:
                    break
            time.sleep(.12)
        if not snapshot:
            warnings.append("未取得今日快照，使用最近可用日线")
        if failed or (snapshot and len(snapshot) < len(requested) * .95):
            warnings.append(f"快照覆盖不完整，收到 {len(snapshot)} / {len(requested)} 只，建议稍后重试")
    if snapshot:
        previous_day = dict(read_day(days[0]))
        common = previous_day.keys() & snapshot.keys()
        if common and sum(abs(previous_day[s][4]-snapshot[s][5]) > .005 for s in common) > len(common)*.1:
            warnings.append("快照前收价与历史数据大范围不一致，已回退到最近可用日线")
            snapshot = {}
    bundle = dict(days=days[::-1], names=names, quotes=snapshot, warnings=warnings,
                  boards=boards, synced=datetime.now(SHANGHAI).strftime("%Y-%m-%d %H:%M:%S"))
    removed = publish_market(bundle)
    if removed:
        log.info("已清理 %d 份过期日线", removed)
    return bundle


def load_market():
    file = CACHE / "latest.json"
    return json.loads(file.read_text(encoding="utf8")) if file.exists() else None
