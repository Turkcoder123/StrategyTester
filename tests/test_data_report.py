import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import data_report


class DataReportTests(unittest.TestCase):
    def test_reports_bid_ask_and_ticks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "xauusd"
            (root / "ask").mkdir(parents=True)
            (root / "ticks").mkdir()
            with (root / "xauusd_1m_2026-01.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["timestamp", "open", "high", "low", "close", "volume"])
                w.writerow(["2026-01-05 10:00:00", 2000, 2002, 1999, 2001, 12])
                w.writerow(["2026-01-05 10:01:00", 2001, 2003, 2000, 2002, 13])
            with (root / "ask" / "xauusd_1m_2026-01.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["timestamp", "open", "high", "low", "close", "volume"])
                w.writerow(["2026-01-05 10:00:00", 2000.2, 2002.2, 1999.2, 2001.2, 12])
            with (root / "ticks" / "xauusd_ticks_2026-01.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["timestamp", "bid", "ask", "bid_volume", "ask_volume"])
                w.writerow(["2026-01-05T10:00:00.000Z", 2000, 2000.2, 1.1, 1.3])
                w.writerow(["2026-01-05T10:00:00.100Z", 2000.1, 2000.3, 1.2, 1.4])
            report = data_report.build_report(Path(temp))
            self.assertEqual(report["datasets"]["m1_bid"]["rows"], 2)
            self.assertEqual(report["datasets"]["m1_ask"]["rows"], 1)
            self.assertEqual(report["datasets"]["historical_quote_ticks"]["rows"], 2)
            self.assertAlmostEqual(report["datasets"]["historical_quote_ticks"]["spread"]["mean"], 0.2)
            self.assertEqual(report["totals"]["rows"], 5)

    def test_empty_directory_is_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            report = data_report.build_report(Path(temp))
            self.assertEqual(report["totals"]["rows"], 0)


if __name__ == "__main__":
    unittest.main()
