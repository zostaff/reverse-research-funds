# Data

This directory is the local cache for source documents. `data/raw/` and
`data/processed/` are gitignored — only this README and `sources.md` are tracked.

## SEBI Jane Street interim order (used by notebook 01)

  - Order page (HTML index):
    https://www.sebi.gov.in/enforcement/orders/jul-2025/interim-order-in-the-matter-of-index-manipulation-by-jane-street-group_95040.html
  - Direct PDF:
    https://www.sebi.gov.in/sebi_data/attachdocs/jul-2025/1751584518593.pdf

Place the file at:

```
data/raw/sebi_jane_street_2025_07_03.pdf
```

The notebook asserts this path exists; download manually before running.

## Form ADV brochures (used by notebook 02)

EDGAR's `submissions/CIK*.json` is the entry point for any adviser CIK. The
`EdgarClient.fetch_adv` helper does best-effort retrieval but the canonical
annual brochures live on IAPD:

  - https://adviserinfo.sec.gov/  (search by adviser name, download Part 2A)

Place the per-year HTML at:

```
data/raw/adv/{fund_slug}/{year}.html
```

## NSE minute bars (used by notebook 03)

NSE does not publish a free minute-bar API. Notebook 03 uses **synthetic** bars
for the walkthrough. To run on real data, store parquet files at:

```
data/processed/minute_bars/{TICKER}/{YYYY-MM-DD}.parquet
```

with columns: `timestamp, open, high, low, close, volume, ltp` (optional
`side`). See `src/reverse_quant/market_data/nse_loader.py` for the contract.

Recommended sources:

  - Truedata (https://www.truedata.in/) — historical minute / tick
  - NSE Data Vendor partners (https://www.nseindia.com/products-services/data-vendor-services)
  - Broker historical APIs (Zerodha Kite Connect, Upstox)
