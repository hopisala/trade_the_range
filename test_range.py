import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import app
import market
from strategy import evaluate, limit, turns


def run_path(values, **kwargs):
    bars = [["20261201", a, max(a, b), min(a, b), b, a]
            for a, b in zip(values[:1]+values[:-1], values)]
    return evaluate("600000.SH", "样本", "sh", bars, **kwargs)


class StrategyTests(unittest.TestCase):
    def test_oscillation(self):
        fast = run_path([10, 11, 10, 11, 10, 11, 10, 11, 10])
        broad = run_path([10, 10.8, 11.6, 10.8, 10, 10.8, 11.6, 10.8, 10])
        single = run_path([10, 10.8, 11.6, 12.4, 13.2, 12.4, 11.6, 10.8, 10])
        noise = run_path([10, 10.1, 10, 10.1, 10, 10.1, 10, 10.1, 10])
        self.assertGreater(fast["score"], 80)
        self.assertGreater(broad["score"], 75)
        self.assertLess(single["score"], broad["score"])
        self.assertLess(noise["score"], 2)

    def test_one_way_limit_streaks(self):
        for path in ([10, 11, 12.1, 13.31, 14.64], [10, 9, 8.1, 7.29, 6.56]):
            result = run_path(path)
            self.assertLessEqual(result["score"], 10)
            self.assertEqual(result["up"]+result["down"], 4)
            self.assertIsNone(result["position"])
        self.assertEqual(run_path([8]*6)["score"], 0)

    def test_pivots(self):
        self.assertEqual(turns([10, 10.2, 10.4, 10.2, 10, 10.4], .03), [2, 4])
        path = [10, 11, 10, 10.5, 10, 10.1]
        self.assertAlmostEqual(run_path(path, depth=2)["position"], 20)
        self.assertLess(run_path(path[:-1]+[9.7])["position"], 0)
        self.assertIsNone(run_path([10, 11, 10])["position"])

    def test_latest_unconfirmed_leg(self):
        result = run_path([10, 11, 10, 10.5, 10, 10.5, 10.2], depth=2)
        self.assertAlmostEqual(result["position"], 40)
        self.assertEqual(result["high"], 10.5)

    def test_limit_close(self):
        for sector, price in [("sh", 11), ("sz", 11), ("gem", 12), ("star", 12), ("bj", 13)]:
            row = ["20261201", 10, price, 9, price, 10]
            self.assertEqual(limit(row, sector, ""), 1)
            self.assertEqual(limit(row + ["145959", price, 9], sector, ""), 0)
            self.assertEqual(limit(row + ["150000", price, 9], sector, ""), 1)
            row[4] = 10
            self.assertEqual(limit(row, sector, ""), 0)
        self.assertEqual(limit(["20261201", 10, 11.06, 10, 11.06, 10.05], "sh", ""), 1)

    def test_bonus(self):
        path = [10, 11, 9.9, 10.89, 9.8]
        self.assertEqual(run_path(path)["parts"][2], 8)
        self.assertEqual(run_path(path, bonus=False)["parts"][2], 0)

    def test_dividend(self):
        bars = [["20261201", 10, 10, 10, 10, 10], ["20261202", 9, 9, 9, 9, 9]]
        result = evaluate("600000.SH", "样本", "sh", bars)
        self.assertEqual(result["score"], 0)
        self.assertEqual(result["candles"][0][3], 9)

    def test_snapshot_fields(self):
        fields = [""] * 49
        for i, v in {2:"920001",3:"13",4:"10",5:"11",6:"90",30:"20261215143000",
                     33:"13",34:"10",47:"13",48:"7"}.items():
            fields[i] = v
        data = ('v_bj920001="' + '~'.join(fields) + '";').encode()
        quote = dict(market.parse_quotes(data, "20261215"))["920001.BJ"]
        self.assertEqual(limit(quote, "bj", ""), 0)
        self.assertFalse(list(market.parse_quotes(data, "20261216")))
        self.assertIsNone(market.board("900901.SH"))

    def test_web(self):
        client = app.app.test_client()
        with client.get("/") as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/api/scan?n=0").status_code, 400)
        self.assertEqual(client.post("/api/refresh", json={"n":500}).status_code, 400)
        d = client.get("/api/scan?demo=1&n=20").json
        self.assertEqual(len(d["dates"]), 21)
        self.assertTrue(any(r["position"] is not None and r["position"] <= 25 and r["score"] >= 50
                            for r in d["items"]))

    def test_partial_quotes(self):
        bundle = dict(days=["20261201", "20261202"], names={"600000.SH":"甲","000001.SZ":"乙"},
                      quotes={"600000.SH":["20261203",10,11,10,11,10,"103000",11,9]}, warnings=[])
        with patch.object(market, "load_market", return_value=bundle), patch.object(
                app, "daily", side_effect=lambda d: {s:[d,10,10,10,10,10] for s in bundle["names"]}):
            dates, stocks, _, missing, msg = app.real_data(1)
        self.assertEqual(dates, ["20261202","20261203"])
        self.assertEqual(missing, 1)
        self.assertIn("盘中", msg)
        self.assertEqual(list(stocks), ["600000.SH"])


class CacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = self.root / "config.json"
        paths = patch.multiple(market, CACHE=self.root, CONFIG=self.config)
        paths.start()
        self.addCleanup(paths.stop)
        self.configure(90)

    def configure(self, count, enabled=True):
        self.config.write_text(json.dumps({"cache": {"auto_cleanup": enabled, "retention_days": count}}))

    def create(self, day):
        path = self.root / (day + ".csv")
        path.write_text("symbol,trade_date,open,high,low,close,pre_close,vol\n")
        return path

    def test_rollover_by_trading_date(self):
        start = date(2025, 1, 1)
        days = [(start + timedelta(days=i)).strftime("%Y%m%d")
                for i in range(150) if (start + timedelta(days=i)).weekday() < 5][:93]
        for day in reversed(days):
            self.create(day)
        bundle = {"days": days[-61:]}
        self.assertEqual(market.publish_market(bundle), 3)
        self.assertEqual(market.load_market(), bundle)
        self.assertEqual(sorted(p.stem for p in self.root.glob("*.csv")), days[-90:])
        self.assertEqual(market.publish_market(bundle), 0)

    def test_protect_active_and_unrelated_files(self):
        self.configure(1)
        files = [self.create(d) for d in ("20261214", "20261215", "20260230", "notes")]
        for name in ("20240101.csv", "20240101.part", "manual.json"):
            path = self.root / name
            path.write_text("manual")
            files.append(path)
        self.assertEqual(market.publish_market({"days": ["20261214", "20261215"]}), 0)
        self.assertTrue(all(p.exists() for p in files))

    def test_disabled_or_invalid_config(self):
        old = self.create("20261214")
        self.create("20261215")
        self.configure(1, False)
        market.publish_market({"days": ["20261215"]})
        for value in (0, -1, True, "1"):
            self.configure(value)
            with self.assertLogs("market", level="WARNING"):
                market.publish_market({"days": ["20261215"]})
        self.assertTrue(old.exists())

    def test_failed_publish_does_not_clean(self):
        self.configure(1)
        old = self.create("20261214")
        self.create("20261215")
        with patch.object(market, "write_file", side_effect=OSError), self.assertRaises(OSError):
            market.publish_market({"days": ["20261215"]})
        self.assertTrue(old.exists())

    def test_retry_locked_file(self):
        self.configure(1)
        old = self.create("20261214")
        self.create("20261215")
        bundle = {"days": ["20261215"]}
        with patch.object(Path, "unlink", side_effect=PermissionError), self.assertLogs("market"):
            self.assertEqual(market.publish_market(bundle), 0)
        self.assertEqual(market.load_market(), bundle)
        self.assertTrue(old.exists())
        self.assertEqual(market.publish_market(bundle), 1)


if __name__ == "__main__":
    unittest.main()
