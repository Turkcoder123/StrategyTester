import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from strategytester.data import collector

UTC = dt.timezone.utc


class CollectorTests(unittest.TestCase):
    def test_incremental_collection_calls_bid_ask_and_ticks(self):
        start = dt.datetime(2026, 1, 1, tzinfo=UTC)
        end = start + dt.timedelta(hours=2)
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(collector.dukascopy, "latest_timestamp", return_value=0), \
                 patch.object(collector.dukascopy, "fetch_range", return_value=[] ) as fetch, \
                 patch.object(collector.dukascopy, "store_rows", return_value=0), \
                 patch.object(collector.dukascopy, "status", return_value={"rows": 0}), \
                 patch.object(collector.dukascopy_ticks, "status", return_value={"last": None, "ticks": 0}), \
                 patch.object(collector.dukascopy_ticks, "download_range", return_value=(2, 0)) as ticks_download:
                result = collector.collect_xauusd(Path(temp), start, end)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual([call.kwargs["side"] for call in fetch.call_args_list], ["B", "A"])
            ticks_download.assert_called_once()\n            self.assertEqual(ticks_download.call_args.kwargs["workers"], 4)
            self.assertIn("m1_bid", result["datasets"])
            self.assertIn("m1_ask", result["datasets"])
            self.assertIn("ticks", result["datasets"])

    def test_rejects_invalid_date_range(self):
        start = dt.datetime(2026, 1, 1, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                collector.collect_xauusd(Path(temp), start, start)


if __name__ == "__main__":
    unittest.main()
