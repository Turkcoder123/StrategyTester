import csv
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from strategytester.data import dukascopy


class DukascopyTests(unittest.TestCase):
    def test_unwrap_jsonp(self):
        self.assertEqual(dukascopy.unwrap_jsonp("cb([1,2]);"), "[1,2]")

    def test_parse_payload(self):
        self.assertEqual(
            dukascopy.parse_payload("cb([[1000,1,2,0.5,1.5,3]]);"),
            [[1000, 1, 2, 0.5, 1.5, 3]],
        )

    def test_parse_payload_rejects_invalid_json(self):
        with self.assertRaises(dukascopy.FeedError):
            dukascopy.parse_payload("not-json")

    def test_store_rows_creates_monthly_csv_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stamp = int(dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.timezone.utc).timestamp() * 1000)
            row = [stamp, 1, 2, 0.5, 1.5, 7]
            self.assertEqual(dukascopy.store_rows(root, [row, row]), 1)
            self.assertEqual(dukascopy.store_rows(root, [row]), 0)
            path = root / "xauusd" / "xauusd_1m_2026-12.csv"
            with path.open(encoding="utf-8", newline="") as handle:
                records = list(csv.DictReader(handle))
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["timestamp"], "2026-12-31 23:59:00")

    def test_ask_data_is_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            stamp = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp() * 1000)
            dukascopy.store_rows(Path(temp), [[stamp, 1, 2, 0.5, 1.5, 7]], "A")
            self.assertTrue((Path(temp) / "xauusd" / "ask" /
                             "xauusd_1m_2026-01.csv").exists())


if __name__ == "__main__":
    unittest.main()
