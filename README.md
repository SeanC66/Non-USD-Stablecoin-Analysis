# Non-USD Stablecoin Analysis

**Are Canadian stablecoins actually being used?** I built a daily pipeline on public on-chain data to find out, and to compare them with other non-USD stablecoins.

**[View the live dashboard](http://insightsanalytics.info/Non-USD-Stablecoin-Analysis/)**

## What I found

Not much, so far, but that's starting to change. The newest coin is already the most used, which isn't much of a surprise given that regulations are still being ironed out. I started this project about 2 weeks before Wealthsimple announced their support of CADD in their new product launch presentation. Their rollout began the week of 2026-11-16, and it already shows up in the data below. Figures are as of 2026-11-28, and weekly figures are for the week of 2026-11-16, counting transfers on Ethereum and Base.

1. **CADD is now the largest Canadian stablecoin, and it's growing fast.** Its supply went from about $3.2M CAD on 2026-11-07 to $14.3M on 2026-11-28, overtaking QCAD ($2.3M) and CADC ($2.1M). The growth began on 2026-11-17, the week Wealthsimple's rollout started, and nearly all of it was minted on Base, which now holds 87% of CADD.
2. **CADD also leads on usage, but in a few hands.** It had 223 active addresses in the week, against 131 for CADC and 7 for QCAD, and moved about $7.7M CAD across 7,307 transfers, up from $0.5M in the week of 2026-10-26. Five wallets hold 95.8% of all CADD, and one holds 63.5%. If those are custodial wallets holding balances for many customers, on-chain address counts would understate how many people actually hold it.
3. **Supply isn't usage.** QCAD has about $2.3M CAD in circulation, nearly all on Ethereum, but it moved just 26 times in the week.
4. **The Canadian market is still tiny next to its peers.** CADD, QCAD and CADC total about $18.7M CAD, roughly 2.6% of EURC's $715M (up from about 1% on 2026-11-07). EURC had 5,222 active addresses in the same week.
5. **Since launch, CADD has grown faster than the other newly regulated coins.** Lined up by days since public launch, CADD had $2.0M CAD at day 180 against QCAD's $0.65M, then reached $14.3M by day 208 with the Wealthsimple rollout. QCAD took a year to reach $2.1M. JPYC, Japan's regulated e-money coin, had $27.3M CAD at its first anniversary, though clean figures for it only start on day 268. The [growth since launch](https://insightsanalytics.info/Non-USD-Stablecoin-Analysis/launch/) page has the chart.

Transfers on Avalanche (JPYC, EURC and XSGD) start loading in December 2026 ([#35](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/35)). Polygon and Arbitrum transfers aren't loaded, but supply on every chain is counted through DefiLlama.

## How it works

```mermaid
flowchart LR
    A[Ethereum public dataset] --> D[Python ingest]
    I[Coinbase CDP SQL API: Base] --> D
    B[Bank of Canada FX] --> D
    C[DefiLlama supply] --> D
    D --> E[(BigQuery)]
    E --> F[dbt models and tests]
    F --> G[Evidence dashboard]
    G --> H[GitHub Pages]
```

GitHub Actions runs the pipeline every morning, tests the data, then rebuilds the site. If the pipeline fails, the last good site stays up.

## Engineering decisions

- **A contract registry instead of token symbols.** The public token list has about 100 contracts using the EURC symbol alone, so ingestion filters by address, never by symbol. [`token_contracts.csv`](transform/seeds/token_contracts.csv) also records which contracts count toward supply.
- **INSERT instead of MERGE.** The Ethereum load has a 10 GB bytes cap, and it rejected the first scheduled runs. BigQuery estimated a MERGE at 1,045 GB, even with a date filter, against 4.2 GB for an `INSERT ... WHERE NOT EXISTS`. The load is now an INSERT that skips rows already loaded, so re-runs never duplicate data.
- **Data tests that caught real issues.** A test that supply never goes negative exposed A7A5 burning more than it had minted. That led to finding that its supply changes outside standard events, so it now comes from DefiLlama ([#17](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/17)). A supply check against Etherscan found BRZ exactly 150M too high, from a 2019 contract now left out of supply ([#16](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/16)).
- **Spam filtered out of usage.** Anyone can send a zero-value transfer to any wallet, and 11.4% of EURC's addresses appear in nothing else. They don't count as active addresses, which keeps the comparison between coins fair.
- **No stored keys.** GitHub Actions signs in to Google Cloud with Workload Identity Federation, which trusts only this repository.

## Limitations

- **Transfers cover Ethereum and Base.** Base transfers come from the free [Coinbase CDP SQL API](https://docs.cdp.coinbase.com/data/sql-api/welcome) for CADD, CADC, XSGD and AUDD ([#10](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/10)). EURC on Base is left out for now: its ~31M transfers would use most of a month's free queries, and a partial history would make its activity look like it started recently. It's listed in `EXCLUDED_ASSETS` in [`ingest/base.py`](ingest/base.py). Supply on other chains comes from DefiLlama. Where DefiLlama doesn't list a chain we load, which today is only XSGD on Base, supply on that chain comes from our own mints and burns instead. `mart_daily_supply`'s `eth_supply_onchain` stays Ethereum only.
- **A7A5's supply is external.** It comes from DefiLlama rather than on-chain events, and A7A5 mainly circulates on Tron, so its Ethereum activity is a partial view.
- **The rouble rate has stopped.** The Bank of Canada stopped publishing it after 2026-04-30. `mart_daily_supply` carries the last rate forward and sets `fx_is_stale` once it's more than 7 days old, so treat A7A5's CAD value from 2026-05-08 onward with caution.
- **Supply jumps when its source changes.** Headline supply moves from Ethereum to all chains on each coin's first DefiLlama day, which isn't real growth. For CADD that day is its launch day, so the dashboard's launch chart uses Ethereum alone.
- **The dashboard is pinned to Evidence 40.1.8.** It's the last release that builds a static site, so it won't get updates.

The dashboard's [Data notes](http://insightsanalytics.info/Non-USD-Stablecoin-Analysis/data-notes/) page has more detail.

## How to run it

You'll need Python 3.12, Node 22 and a Google Cloud project. [`docs/gcp_setup.md`](docs/gcp_setup.md) covers the cloud setup, and [`backfill/`](backfill/) loads Ethereum history before the first run.

```bash
gcloud auth application-default login
pip install -r requirements.txt

# Load the latest data. Base needs a CDP Secret API key in CDP_API_KEY_ID and
# CDP_API_KEY_SECRET. Its first run backfills each contract from its first
# transfer (~55 queries); later runs re-read the last 24 hours (--lookback-hours)
# and skip rows already loaded. --base-max-queries caps CDP queries per run
# (default 100); a capped run resumes from where it stopped.
python -m ingest ethereum base boc defillama

# Build and test the models
cd transform
cp profiles.example.yml profiles.yml
DBT_PROFILES_DIR=. dbt deps
# Without a prefix, dbt writes to the production seeds/staging/marts datasets
# the dashboard reads. Use a prefix for local work: dev_seeds, dev_staging, dev_marts.
DBT_PROFILES_DIR=. DBT_DATASET_PREFIX=dev_ dbt build
# To test a loader without touching raw, load into a scratch dataset
# (RAW_DATASET=dev_raw python -m ingest ...) and point dbt's sources at it
# with DBT_RAW_DATASET=dev_raw. The scratch dataset needs every raw table,
# for example as views over raw.

# Preview the dashboard
cd ../reports
npm ci
npm run sources
npm run dev
```

Unit tests run with `pytest`.
