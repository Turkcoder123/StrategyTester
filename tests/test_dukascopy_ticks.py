import csv, datetime as dt, lzma, struct, tempfile, unittest, sys
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from strategytester.data import dukascopy_ticks as ticks

class DukascopyTickTests(unittest.TestCase):
    def test_archive_url_zero_based_month(self):
        hour = dt.datetime(2010, 1, 2, 3, tzinfo=dt.timezone.utc)
        self.assertTrue(ticks.archive_url(hour).endswith("/2010/00/02/03h_ticks.bi5"))

    def test_decode_archive(self):
        hour = dt.datetime(2026, 1, 2, 3, tzinfo=dt.timezone.utc)
        record = struct.pack(">IIIff", 1500, 2300000, 2299000, 1.25, 2.5)
        rows = ticks.decode_archive(lzma.compress(record, format=lzma.FORMAT_ALONE), hour)
        self.assertEqual(rows[0][1:], [2299.0, 2300.0, 2.5, 1.25])
        self.assertEqual(rows[0][0], int((hour + dt.timedelta(milliseconds=1500)).timestamp() * 1000))

    def test_store_monthly_and_deduplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            stamp = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp() * 1000)
            row = [stamp, 2299.0, 2300.0, 2.5, 1.25]
            self.assertEqual(ticks.store_rows(Path(temp), [row, row]), 1)
            self.assertEqual(ticks.store_rows(Path(temp), [row]), 0)
            path = Path(temp) / "xauusd" / "ticks" / "xauusd_ticks_2026-01.csv"
            with path.open(encoding="utf-8", newline="") as handle:
                data = list(csv.DictReader(handle))
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["bid"], "2299")


    def test_download_range_uses_parallel_workers(self):
        start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        end = start + dt.timedelta(hours=5)
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(ticks, 'fetch_hour', return_value=[]) as fetch, patch.object(ticks, 'store_rows', return_value=0):
                hours, count = ticks.download_range(Path(temp), start, end, workers=3, pause=0)
        self.assertEqual(hours, 5)
        self.assertEqual(count, 0)
        self.assertEqual(fetch.call_count, 5)

    def test_download_range_rejects_invalid_worker_count(self):
        start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                ticks.download_range(Path(temp), start, start + dt.timedelta(hours=1), workers=0)

if __name__ == "__main__":
    unittest.main()
