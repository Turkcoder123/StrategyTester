"""Deterministic, closed-candle Smart Money Concepts primitives."""
from __future__ import annotations


def analyze(candles, swing_length=3, max_items=120):
    """Return confirmed swings, BOS/CHoCH, three-candle FVGs and simple OB zones.

    A pivot at i is only confirmed after swing_length candles have closed to its
    right. All event timestamps therefore refer to closed candles; no lookahead
    values are exposed to the chart at the time of formation.
    """
    rows = list(candles or [])
    n = len(rows)
    if n < swing_length * 2 + 3:
        return {"swings": [], "structure": [], "fvg": [], "order_blocks": []}

    highs = [float(x["high"]) for x in rows]
    lows = [float(x["low"]) for x in rows]
    closes = [float(x["close"]) for x in rows]
    swings = []
    pivot_high = pivot_low = None
    for i in range(swing_length, n - swing_length):
        left_h = highs[i - swing_length:i]
        right_h = highs[i + 1:i + swing_length + 1]
        left_l = lows[i - swing_length:i]
        right_l = lows[i + 1:i + swing_length + 1]
        if highs[i] > max(left_h) and highs[i] >= max(right_h):
            pivot_high = {"time": int(rows[i + swing_length]["time"]),
                          "pivot_time": int(rows[i]["time"]),
                          "price": highs[i], "kind": "high"}
            swings.append(pivot_high)
        if lows[i] < min(left_l) and lows[i] <= min(right_l):
            pivot_low = {"time": int(rows[i + swing_length]["time"]),
                         "pivot_time": int(rows[i]["time"]),
                         "price": lows[i], "kind": "low"}
            swings.append(pivot_low)

    # Replay candles in order; only pivots already confirmed at that candle
    # can be broken. A level is consumed once to avoid duplicate break labels.
    confirmed_high = confirmed_low = None
    high_cursor = low_cursor = 0
    high_swings = sorted((s for s in swings if s["kind"] == "high"), key=lambda s: s["time"])
    low_swings = sorted((s for s in swings if s["kind"] == "low"), key=lambda s: s["time"])
    structure = []
    trend = 0
    last_bull_ob = last_bear_ob = None
    order_blocks = []
    for i, candle in enumerate(rows):
        stamp = int(candle["time"])
        while high_cursor < len(high_swings) and high_swings[high_cursor]["time"] <= stamp:
            confirmed_high = high_swings[high_cursor]
            high_cursor += 1
        while low_cursor < len(low_swings) and low_swings[low_cursor]["time"] <= stamp:
            confirmed_low = low_swings[low_cursor]
            low_cursor += 1
        if confirmed_high and closes[i] > confirmed_high["price"]:
            direction = 1
            event = "BOS" if trend in (0, 1) else "CHoCH"
            structure.append({"time": stamp, "level": confirmed_high["price"],
                              "direction": "bullish", "event": event})
            trend = direction
            confirmed_high = None
            # Last bearish candle before the break is a provisional bullish OB.
            for j in range(i - 1, max(-1, i - 12), -1):
                if closes[j] < float(rows[j]["open"]):
                    last_bull_ob = {"time": int(rows[j]["time"]),
                                    "top": highs[j], "bottom": lows[j],
                                    "direction": "bullish"}
                    order_blocks.append(last_bull_ob)
                    break
        if confirmed_low and closes[i] < confirmed_low["price"]:
            direction = -1
            event = "BOS" if trend in (0, -1) else "CHoCH"
            structure.append({"time": stamp, "level": confirmed_low["price"],
                              "direction": "bearish", "event": event})
            trend = direction
            confirmed_low = None
            for j in range(i - 1, max(-1, i - 12), -1):
                if closes[j] > float(rows[j]["open"]):
                    last_bear_ob = {"time": int(rows[j]["time"]),
                                    "top": highs[j], "bottom": lows[j],
                                    "direction": "bearish"}
                    order_blocks.append(last_bear_ob)
                    break

    fvg = []
    for i in range(2, n):
        # Three-candle imbalance; middle candle is closed before detection.
        if lows[i] > highs[i - 2]:
            fvg.append({"time": int(rows[i]["time"]), "top": lows[i],
                        "bottom": highs[i - 2], "direction": "bullish"})
        elif highs[i] < lows[i - 2]:
            fvg.append({"time": int(rows[i]["time"]), "top": lows[i - 2],
                        "bottom": highs[i], "direction": "bearish"})

    return {
        "swings": swings[-max_items:],
        "structure": structure[-max_items:],
        "fvg": fvg[-max_items:],
        "order_blocks": order_blocks[-max_items:],
    }
