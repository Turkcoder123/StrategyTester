# StrategyTester

A modular Python workspace for historical market data, strategy research and backtesting. The first module downloads XAU/USD one-minute candles from Dukascopy.

## Requirements

- Python 3.10+
- No third-party runtime dependencies
- Internet access for data downloads

## Quick start

```bash
python update_data.py --since 2025-01-01
```

This downloads available XAU/USD M1 BID candles from the requested UTC date through the latest completed minute. Data is stored in monthly CSV files under `data/xauusd/`.

Run a single incremental update:

```bash
python update_data.py
```

Keep the process running and check for new candles every 15 minutes:

```bash
python update_data.py --loop --interval 15
```

Or schedule a one-shot update with cron:

```cron
*/15 * * * * cd /path/to/StrategyTester && python update_data.py --quiet
```

Other useful commands:

```bash
python update_data.py --status
python update_data.py --since 2024-01-01 --data-dir ./market-data
python update_data.py --offer-side ASK
python update_data.py --help
python -m unittest discover -s tests -v
```

## Data format

One file per UTC calendar month:

```
data/xauusd/xauusd_1m_YYYY-MM.csv
```

Columns:

```csv
timestamp,open,high,low,close,volume
2026-12-31 23:59:00,....,....,....,....,....
```

- Timestamps are UTC.
- Default side is BID. ASK data is stored separately under `data/xauusd/ask/`.
- Existing rows are not duplicated when a refresh is repeated.
- Only completed minutes are requested.
- The downloaded volume is the volume field supplied by Dukascopy; it should not be interpreted as centralized exchange contract volume.
- This feed is price-bar data, not tick-by-tick data or an order book.

## Source and limitations

The data source is Dukascopy's public chart service (`freeserv.dukascopy.com/2.0/index.php`). No API key is required. Availability, historical depth, and service behavior are controlled by Dukascopy and can change. This module does not guarantee uninterrupted coverage or exchange-grade consolidated pricing.

## Project layout

```
update_data.py
src/strategytester/data/dukascopy.py
tests/test_dukascopy.py
```

## Next modules

The project is intentionally separated so the data layer can later be reused by candle aggregation, indicators, strategy execution, backtesting, and performance analytics. Those modules are not implemented yet.
