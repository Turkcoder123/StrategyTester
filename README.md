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
- This M1 feed is price-bar data; a separate tick downloader is documented below.

## Historical tick data

Download raw Dukascopy XAU/USD bid/ask ticks from hourly BI5 archives:

```bash
python download_ticks.py --since 2010-01-01
python download_ticks.py --since 2026-12-31T00:00:00Z --until 2027-01-01T00:00:00Z
python download_ticks.py --status
```

Tick files are stored by UTC month under `data/xauusd/ticks/` with columns `timestamp,bid,ask,bid_volume,ask_volume`. An explicit `--since` is required because multi-year tick history is very large and can take substantial time. The downloader checks hourly archives, skips missing (HTTP 404) hours, and appends only timestamps newer than the last row in each monthly file.

Dukascopy bid/ask volume fields represent quote-side liquidity, not centralized executed trade volume. Tick data helps model spread and quote changes, but it is not a historical exchange order book or full market-by-order depth.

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
