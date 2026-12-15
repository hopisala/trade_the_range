"""Local-only web application."""
import math
import random
import threading
from datetime import date, timedelta
from functools import lru_cache

from flask import Flask, jsonify, request

import market
from strategy import evaluate

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
lock = threading.Lock()
job = {"running": False, "message": "", "error": ""}


def progress(text):
    job["message"] = text


def update(n):
    try:
        market.refresh(n, list(market.BOARDS), progress)
        progress("行情已更新")
    except Exception as exc:
        job["error"] = f"同步中断，已有缓存保留。{exc}"
    finally:
        job["running"] = False


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/status")
def status():
    saved = market.load_market()
    return jsonify(**job, cached=len(saved["days"]) - 1 if saved else 0,
                   synced=saved["synced"] if saved else "")


@app.post("/api/refresh")
def refresh():
    data = request.get_json()
    if not isinstance(data, dict) or type(data.get("n")) is not int or not 5 <= data["n"] <= 60:
        return jsonify(error="周期应为 5 至 60 个交易日"), 400
    with lock:
        if not job["running"]:
            job.update(running=True, message="正在连接行情源", error="")
            threading.Thread(target=update, args=(data["n"],), daemon=True).start()
    return status()


@lru_cache(maxsize=61)
def daily(day):
    return dict(market.read_day(day))


def example(n):
    rng = random.Random(170)
    days = []
    d = date(2025, 3, 28)
    while len(days) <= 60:
        if d.weekday() < 5:
            days.append(d.strftime("%Y%m%d"))
        d -= timedelta(days=1)
    series = {}
    for i in range(40):
        sector = list(market.BOARDS)[i % 5]
        price = 10 + i / 2
        bars = []
        for j, day in enumerate(reversed(days)):
            change = math.sin(j * (0.54 + (i % 7)*.29) + i*.6) * (.09 - .0016*i)
            close = round(price * (1 + change + rng.uniform(-.008, .008)), 2)
            if sector in ("sh", "sz") and j in (46, 56):
                close = round(price * (1.1 if j == 46 else .9) + 1e-8, 2)
            high = min(round(max(price, close) * 1.01, 2), round(price*1.1+1e-8, 2))
            low = max(round(min(price, close) * .989, 2), round(price*.9+1e-8, 2))
            bars.append([day, price, high, low, close, price])
            price = close
        series[f"DEMO{i+1:02}"] = (f"模拟样本 {i+1:02}", sector, bars[-n-1:])
    return days[:n+1][::-1], series, [], 0, "模拟数据"


def real_data(n):
    # Load the snapshot and its referenced files before a concurrent sync can evict them.
    with market.CACHE_LOCK:
        bundle = market.load_market()
        if not bundle or len(bundle["days"]) <= n:
            raise ValueError("本地日线不足，请先同步行情")
        quotes = bundle["quotes"]
        dates = bundle["days"][-(n if quotes else n+1):]
        layers = [daily(d) for d in dates]
    message = "收盘日线"
    warnings = bundle["warnings"].copy()
    if quotes:
        layers.append(quotes)
        dates.append(next(iter(quotes.values()))[0])
        times = [b[6] for b in quotes.values()]
        if min(times) < "150000":
            message = "盘中试算"
            warnings.append("未收盘的快照不计当天封板")
        else:
            message = "收盘快照"
        message += " " + min(times)[:2] + ":" + min(times)[2:4] + " – " + max(times)[:2] + ":" + max(times)[2:4]
    result = {}
    for symbol, name in bundle["names"].items():
        if not all(symbol in layer for layer in layers):
            continue
        rows = [layer[symbol] for layer in layers]
        if any(not all(math.isfinite(v) and v > 0 for v in b[1:6]) for b in rows):
            continue
        result[symbol] = (name, market.board(symbol), rows)
    return dates, result, warnings, len(bundle["names"]) - len(result), message


@app.get("/api/scan")
def scan():
    try:
        n, depth, amp = (int(request.args.get(k, default)) for k, default in
                         [("n", 20), ("depth", 4), ("amp", 7)])
        step = float(request.args.get("step", 3))
        if not (5 <= n <= 60 and 2 <= depth <= 10 and 0 <= amp <= 15 and .5 <= step <= 20):
            raise ValueError("参数超出范围")
        demo = request.args.get("demo") == "1"
        dates, series, warnings, skipped, message = (example if demo else real_data)(n)
    except (ValueError, OSError) as exc:
        return jsonify(error=str(exc)), 400
    bonus = request.args.get("bonus") != "0"
    items = [evaluate(s, name, sector, bars, step/100, depth, bonus, amp)
             for s, (name, sector, bars) in series.items()]
    items.sort(key=lambda x: -x["score"])
    return jsonify(dates=dates, items=items, skipped=skipped, message=message, warnings=warnings)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8765, threaded=True)
