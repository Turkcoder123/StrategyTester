import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import server


class DashboardApiTests(unittest.TestCase):
    def test_load_and_aggregate_candles(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "xauusd"
            root.mkdir()
            path = root / "xauusd_1m_2027-01.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(("timestamp", "open", "high", "low", "close", "volume"))
                w.writerow(("2027-01-01 10:00:00", 10, 12, 9, 11, 3))
                w.writerow(("2027-01-01 10:01:00", 11, 13, 10, 12, 4))
                w.writerow(("2027-01-01 10:02:00", 12, 14, 11, 13, 5))
            rows = server.load_candles(Path(temp))
            tail = server.load_candles(Path(temp), limit=2)
            self.assertEqual([row["time"] for row in tail], [row["time"] for row in rows[-2:]])
            bars = server.aggregate(rows, 2)
            self.assertEqual(len(bars), 2)
            self.assertEqual(bars[0]["open"], 10)
            self.assertEqual(bars[0]["high"], 13)
            self.assertEqual(bars[0]["low"], 9)
            self.assertEqual(bars[0]["close"], 12)
            self.assertEqual(bars[0]["volume"], 7)

    def test_status_empty_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            result = server.get_status(Path(temp))
            self.assertEqual(result["m1"]["rows"], 0)
            self.assertEqual(result["ticks"]["rows"], 0)
            self.assertEqual(result["live_provider"], "not_configured")

    def test_tick_ingest_persists_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            item = {"time": 1798797600, "bid": 2650.1, "ask": 2650.3,
                    "bid_volume": 1.2, "ask_volume": 1.4}
            self.assertEqual(server.append_tick(Path(temp), item), 1)
            result = server.load_ticks(Path(temp), 10)
            self.assertEqual(len(result), 1)
            self.assertAlmostEqual(result[0]["ask"] - result[0]["bid"], 0.2, places=6)
            self.assertEqual(server.load_ticks(Path(temp), 1), result[-1:])


if __name__ == "__main__":
    unittest.main()
