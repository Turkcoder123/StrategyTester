import csv, datetime as dt, lzma, struct, tempfile, unittest, sys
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

if __name__ == "__main__":
    unittest.main()
