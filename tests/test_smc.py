import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from strategytester.smc import analyze


class SMCTests(unittest.TestCase):
    def candle(self, i, open_, high, low, close):
        return {"time": 1_800_000_000 + i * 60, "open": open_,
                "high": high, "low": low, "close": close, "volume": 1}

    def test_fvg_and_confirmed_swing(self):
        rows = [
            self.candle(0, 10, 11, 9, 10),
            self.candle(1, 10, 12, 9, 11),
            self.candle(2, 11, 13, 10, 12),
            self.candle(3, 12, 14, 11, 13),
            self.candle(4, 13, 15, 12, 14),
            self.candle(5, 14, 20, 13, 18),
            self.candle(6, 18, 17, 14, 15),
            self.candle(7, 15, 16, 13, 14),
            self.candle(8, 14, 16, 12, 15),
            self.candle(9, 15, 17, 14, 16),
            self.candle(10, 16, 23, 19, 22),
        ]
        result = analyze(rows, swing_length=2)
        high_swings = [item for item in result["swings"] if item["kind"] == "high"]
        self.assertTrue(any(item["pivot_time"] == rows[5]["time"] for item in high_swings))
        self.assertTrue(all(item["time"] > item["pivot_time"] for item in high_swings))
        self.assertTrue(result["fvg"])

    def test_liquidity_sweep_and_dealing_range(self):
        rows = [
            self.candle(0, 10, 11, 9, 10),
            self.candle(1, 10, 12, 9, 11),
            self.candle(2, 11, 11, 9.5, 10.5),
            self.candle(3, 10.5, 12.5, 10, 11.5),
            self.candle(4, 11.5, 12, 10.5, 11),
            self.candle(5, 11, 11.5, 9, 10),
            self.candle(6, 10, 11, 8.5, 9),
            self.candle(7, 9, 10, 9, 9.5),
            self.candle(8, 9.5, 10, 9, 9.7),
        ]
        result = analyze(rows, swing_length=1)
        self.assertTrue(any(x["kind"] == "buy_side_sweep" for x in result["liquidity"]))
        self.assertIsNotNone(result["dealing_range"])
        self.assertIn(result["dealing_range"]["zone"], {"premium", "discount", "equilibrium"})

    def test_short_input_returns_empty_shapes(self):
        result = analyze([self.candle(0, 1, 2, 0, 1)], swing_length=2)
        self.assertEqual(result, {"swings": [], "structure": [], "fvg": [], "order_blocks": [], "liquidity": [], "dealing_range": None})


if __name__ == "__main__":
    unittest.main()
