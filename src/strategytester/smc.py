"""Closed-candle Smart Money Concepts analysis for OHLCV candle sequences."""
from __future__ import annotations


def _zone_state(zone, rows, start_index):
    """Annotate a zone with first mitigation/invalidation after its creation."""
    top, bottom = zone["top"], zone["bottom"]
    direction = zone["direction"]
    state, mitigated_at, invalidated_at = "active", None, None
    for candle in rows[start_index + 1:]:
        high, low, close = float(candle["high"]), float(candle["low"]), float(candle["close"])
        stamp = int(candle["time"])
        invalid = close < bottom if direction == "bullish" else close > top
        if invalid:
            state, invalidated_at = "invalidated", stamp
            break
        if low <= top and high >= bottom and state == "active":
            state, mitigated_at = "mitigated", stamp
    zone["status"] = state
    if mitigated_at is not None:
        zone["mitigated_time"] = mitigated_at
    if invalidated_at is not None:
        zone["invalidated_time"] = invalidated_at
    return zone


def analyze(candles, swing_length=3, max_items=120, equal_tolerance=0.15):
    """Calculate confirmed swings, structure, liquidity, FVG/OB and dealing range.

    Pivot events are timestamped at confirmation (not at the historical pivot),
    and only closed candles are processed. No future candle is used to create a
    signal at an earlier timestamp.
    """
    rows = list(candles or [])
    n = len(rows)
    empty = {"swings": [], "structure": [], "fvg": [], "order_blocks": [],
             "liquidity": [], "dealing_range": None}
    if n < swing_length * 2 + 3:
        return empty

    highs = [float(x["high"]) for x in rows]
    lows = [float(x["low"]) for x in rows]
    closes = [float(x["close"]) for x in rows]
    opens = [float(x["open"]) for x in rows]
    swings = []
    for i in range(swing_length, n - swing_length):
        if highs[i] > max(highs[i - swing_length:i]) and highs[i] >= max(highs[i + 1:i + swing_length + 1]):
            swings.append({"time": int(rows[i + swing_length]["time"]),
                           "pivot_time": int(rows[i]["time"]), "price": highs[i], "kind": "high"})
        if lows[i] < min(lows[i - swing_length:i]) and lows[i] <= min(lows[i + 1:i + swing_length + 1]):
            swings.append({"time": int(rows[i + swing_length]["time"]),
                           "pivot_time": int(rows[i]["time"]), "price": lows[i], "kind": "low"})

    high_swings = sorted((x for x in swings if x["kind"] == "high"), key=lambda x: x["time"])
    low_swings = sorted((x for x in swings if x["kind"] == "low"), key=lambda x: x["time"])
    confirmed_high = confirmed_low = None
    high_cursor = low_cursor = 0
    trend = 0
    structure, order_blocks, liquidity = [], [], []
    broken_highs, broken_lows = set(), set()

    # Equal highs/lows are grouped from confirmed pivots, not unconfirmed extrema.
    for kind, items in (("high", high_swings), ("low", low_swings)):
        for i, pivot in enumerate(items):
            matches = [x for x in items[:i] if abs(x["price"] - pivot["price"]) <= equal_tolerance]
            if matches:
                anchor = matches[-1]
                liquidity.append({"time": pivot["time"], "pivot_time": pivot["pivot_time"],
                                  "price": (anchor["price"] + pivot["price"]) / 2,
                                  "kind": "equal_highs" if kind == "high" else "equal_lows",
                                  "status": "available"})

    # Replay all candles in order. Confirmed swing levels can be broken/swept.
    for i, candle in enumerate(rows):
        stamp = int(candle["time"])
        while high_cursor < len(high_swings) and high_swings[high_cursor]["time"] <= stamp:
            confirmed_high = high_swings[high_cursor]
            high_cursor += 1
        while low_cursor < len(low_swings) and low_swings[low_cursor]["time"] <= stamp:
            confirmed_low = low_swings[low_cursor]
            low_cursor += 1

        if confirmed_high and id(confirmed_high) not in broken_highs:
            level = confirmed_high["price"]
            if highs[i] > level and closes[i] < level:
                liquidity.append({"time": stamp, "level_time": confirmed_high["time"],
                                  "price": level, "kind": "buy_side_sweep", "status": "swept"})
                broken_highs.add(id(confirmed_high))
            elif closes[i] > level:
                event = "BOS" if trend in (0, 1) else "CHoCH"
                structure.append({"time": stamp, "level": level, "direction": "bullish", "event": event})
                trend = 1
                broken_highs.add(id(confirmed_high))
                for j in range(i - 1, max(-1, i - 12), -1):
                    if closes[j] < opens[j]:
                        order_blocks.append(_zone_state({"time": int(rows[j]["time"]),
                            "top": highs[j], "bottom": lows[j], "direction": "bullish"}, rows, j))
                        break

        if confirmed_low and id(confirmed_low) not in broken_lows:
            level = confirmed_low["price"]
            if lows[i] < level and closes[i] > level:
                liquidity.append({"time": stamp, "level_time": confirmed_low["time"],
                                  "price": level, "kind": "sell_side_sweep", "status": "swept"})
                broken_lows.add(id(confirmed_low))
            elif closes[i] < level:
                event = "BOS" if trend in (0, -1) else "CHoCH"
                structure.append({"time": stamp, "level": level, "direction": "bearish", "event": event})
                trend = -1
                broken_lows.add(id(confirmed_low))
                for j in range(i - 1, max(-1, i - 12), -1):
                    if closes[j] > opens[j]:
                        order_blocks.append(_zone_state({"time": int(rows[j]["time"]),
                            "top": highs[j], "bottom": lows[j], "direction": "bearish"}, rows, j))
                        break

    fvg = []
    for i in range(2, n):
        zone = None
        if lows[i] > highs[i - 2]:
            zone = {"time": int(rows[i]["time"]), "top": lows[i],
                    "bottom": highs[i - 2], "direction": "bullish"}
        elif highs[i] < lows[i - 2]:
            zone = {"time": int(rows[i]["time"]), "top": lows[i - 2],
                    "bottom": highs[i], "direction": "bearish"}
        if zone:
            fvg.append(_zone_state(zone, rows, i))

    # Most recent confirmed high/low define the current dealing range.
    latest_high = high_swings[-1] if high_swings else None
    latest_low = low_swings[-1] if low_swings else None
    dealing_range = None
    if latest_high and latest_low and latest_high["price"] > latest_low["price"]:
        top, bottom = latest_high["price"], latest_low["price"]
        equilibrium = (top + bottom) / 2
        last_close = closes[-1]
        dealing_range = {"high": top, "low": bottom, "equilibrium": equilibrium,
                         "current_price": last_close,
                         "zone": "premium" if last_close > equilibrium else
                                 "discount" if last_close < equilibrium else "equilibrium",
                         "high_time": latest_high["time"], "low_time": latest_low["time"]}

    return {"swings": swings[-max_items:], "structure": structure[-max_items:],
            "fvg": fvg[-max_items:], "order_blocks": order_blocks[-max_items:],
            "liquidity": liquidity[-max_items:], "dealing_range": dealing_range}
