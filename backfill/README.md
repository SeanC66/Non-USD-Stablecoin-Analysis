# Backfill queries for raw data ingestion

| File | What it does |
|---|---|
| `ethereum_backfill.sql` | The original one-time `CREATE TABLE ... AS` load of full history for the first set of contracts (~0.95 TiB). Historical; don't rerun it. |
| `ethereum_backfill_contracts.sql` | Template for backfilling contracts that were seeded later. `python -m ingest.backfill` renders and runs it. |
| `../ingest/sql/evm_logs_insert.sql` | Log-based chains (Avalanche). `python -m ingest.backfill --chain avalanche` runs it; see [Avalanche](#avalanche-35). |

## Why new contracts need a backfill

The daily incremental (`ingest/sql/ethereum_incremental.sql`) only looks back 24 hours from the
table's watermark. A newly seeded contract therefore gets transfers from its seed date onward and
none of its history.

## Cost

`bigquery-public-data.crypto_ethereum.token_transfers` is partitioned by date but **not clustered
by token**. The bill depends on the date range, not on how many contracts are listed. So:

- backfill all new contracts in **one pass**, starting from the **earliest deployment date**;
- **dry-run first**, and check the estimate plus ~40 GB/month of daily runs fits the remaining
  1 TiB monthly free tier; if it doesn't, split the range across two calendar months;
- always set a cap (`--max-gb`) on the real run.

The template uses literal `TIMESTAMP` bounds. With query parameters or script variables the
estimate can't prune partitions and prices the whole table (the lesson from PR #9).
`NOT EXISTS` on `(transaction_hash, log_index)` makes reruns, overlapping split windows and
overlap with the daily incremental safe.

## How to run

```bash
# 1. Estimate (bills nothing). The window is [start, end), dates are UTC midnight.
python -m ingest.backfill --assets JPYC AUDD --start 2023-09-07 --end 2026-11-23 --dry-run

# Optional: inspect the rendered SQL.
python -m ingest.backfill --assets JPYC AUDD --start 2023-09-07 --end 2026-11-23 --print-sql

# 2. Real run, capped a little above the estimate. --max-gb is required.
python -m ingest.backfill --assets JPYC AUDD --start 2023-09-07 --end 2026-11-23 --max-gb 700
```

`--assets` resolves Ethereum addresses from `transform/seeds/token_contracts.csv`;
`--contracts 0x...` adds explicit addresses. Set `--end` to the day after the run date so the
window reaches the daily incremental's coverage; the overlap is deduplicated.

To split, run consecutive windows that share a boundary, e.g. `--start 2023-09-07 --end 2025-11-01`
in one month and `--start 2025-11-01 --end 2026-11-23` (or later) in the next.

## JPYC and AUDD (#33)

Deployment (proxy contract creation; ERC-20 `Transfer` events are emitted from the proxy address):

| Asset | Contract | Block | Timestamp (UTC) | Creation tx |
|---|---|---|---|---|
| AUDD | `0x4cce605ed955295432958d8951d0b176c10720d5` | 18,083,094 | 2023-09-07 07:33:59 | `0xc30e3baaeda08387366a9704080e8142364fdf652d81c2e1f7d3d7163538d2a0` |
| JPYC | `0xe7c3d8c9a439fede00d2600032d5db0be71c3c29` | 22,622,960 | 2025-06-03 08:32:35 | `0x5f9618fe7f2ea9a06abf1b94d731b8dd461b1388a9f63d83081f27613a1f25a7` |

Sources: Blockscout (`eth.blockscout.com/api/v2/addresses/<addr>` → `creation_transaction_hash`),
cross-checked with `eth_getTransactionByHash` (`to: null`, block number) and
`eth_getBlockByNumber` (timestamp) on a public RPC. The pass starts at AUDD's deployment date,
2023-09-07.

Dry-run estimates (2026-11-22, `--end 2026-11-23`):

| Window | Bytes processed | GB | TiB |
|---|---:|---:|---:|
| 2023-09-07 → 2026-11-23 (full) | 671,378,674,451 | 671.38 | 0.611 |
| 2023-09-07 → 2025-11-01 | | 329.18 | 0.299 |
| 2025-11-01 → 2026-11-23 | | 342.46 | 0.312 |
| 2023-09-07 → 2025-06-03 (before JPYC) | | 239.99 | 0.218 |
| 2025-06-03 → 2026-11-23 | | 431.57 | 0.393 |

Of the full estimate, the `NOT EXISTS` against `raw` accounts for about 0.13 GB
(128,786,364 bytes); the rest is the public table. Recent partitions are larger, so the last
year costs more than the two years before it.

## Run log

| Date (UTC) | Assets | Window | Estimate (GB) | GB billed | Rows inserted | Job ID |
|---|---|---|---:|---:|---:|---|
| 2026-11-22 | JPYC, AUDD | 2023-09-07 → 2026-11-23 | 671.38 | 671.43 | 126,925 (AUDD 22,334; JPYC 104,591) | `0464c490-f678-4a3f-8851-f341885132b4` |

## Avalanche (#35)

Avalanche C-chain transfers come from the raw logs view
`bigquery-public-data.goog_blockchain_avalanche_contract_chain_us.logs`, decoded in SQL by
`ingest/sql/evm_logs_insert.sql` into `raw.evm_token_transfers` (one table for every log-based
chain, with a `chain` column). The same template serves the backfill and the daily load
(`python -m ingest avalanche`).

The view is partitioned by day and clustering on `address` doesn't reduce the bill, so, as on
Ethereum, cost depends on the date range only. The backfill always scans every seeded Avalanche
contract (JPYC, EURC, XSGD) in one pass.

The daily load starts from a per-chain watermark in `raw.ingest_watermarks`: the end of the last
window scanned, not the newest transfer. A real backfill sets it when the chain has none, and
moves it forward only when the window joins the range already scanned, so the January backfill
of 2025 history leaves it alone. The daily load refuses to run with no watermark, or with one
more than 30 days old.

Dry-run estimates (2026-11-23, 3 contracts):

| Window | GB | TiB |
|---|---:|---:|
| 2026-01-01 → 2026-12-01 (December; data through 2026-11-23 so far) | 706.66 | 0.643 |
| 2025-10-27 → 2026-01-01 (January: JPYC launch onward; dry run 2026-11-28) | 114.91 | 0.105 |
| 2023-02-28 → 2026-01-01 (full history; not planned) | 858.65 | 0.781 |
| 2026-10-01 → 2026-11-01 (one month) | 16.26 | 0.015 |
| 2026-11-21 (one day) | 0.89 | 0.001 |
| 2026-11-21 05:17 → 2026-11-22 11:17 (a daily run: 6 h overlap) | 1.14 | 0.001 |

A daily run is about 1.1 GB, or about 34 GB a month.

### Schedule

No Avalanche scans in November. The daily step in `.github/workflows/daily.yml` is off until
the repository variable `AVALANCHE_DAILY` is `true`.

**December 1 (UTC):**

```bash
# 1. Estimate the 2026 window (expect ~713 GB: 706.66 GB plus ~0.9 GB a day after 2026-11-23).
python -m ingest.backfill --chain avalanche --start 2026-01-01 --end 2026-12-01 --dry-run

# 2. Run it. Creates raw.evm_token_transfers and raw.ingest_watermarks, and sets the
#    Avalanche watermark to 2026-12-01 00:00 UTC.
python -m ingest.backfill --chain avalanche --start 2026-01-01 --end 2026-12-01 --max-gb 760

# 3. Estimate the first daily run (expect ~1-1.5 GB).
python -m ingest.evm_logs --chain avalanche --dry-run

# 4. Switch on the daily load (picked up by the 11:17 UTC schedule).
gh variable set AVALANCHE_DAILY --body true
```

**January (on or after January 1):** load from JPYC's public launch on 2025-10-27, so JPYC's
early adoption on Avalanche is complete for the growth-since-launch comparison (#36). The scan
covers all three contracts, so EURC and XSGD get the same window at no extra cost.

```bash
python -m ingest.backfill --chain avalanche --start 2025-10-27 --end 2026-01-01 --dry-run   # ~115 GB
python -m ingest.backfill --chain avalanche --start 2025-10-27 --end 2026-01-01 --max-gb 130
```

Then close #35. Earlier history (EURC from its 2023-02-28 deployment, XSGD from 2024-05-03,
JPYC's pre-launch test transfers from 2025-06-03) isn't loaded: the full window would cost
about 859 GB, and those coins' early Avalanche usage isn't part of the launch comparison.
Because of that gap, `assert_supply_never_negative` keeps skipping Avalanche
(`supply_history_incomplete_chains` in `transform/dbt_project.yml`); Avalanche supply comes
from DefiLlama, not from these transfers. Cross-chain activity has no Avalanche transfers
before 2025-10-27 (before 2026-01-01 until the January run).

To pause the daily load (for example if a month's quota runs short), delete the variable:
`gh variable delete AVALANCHE_DAILY`. The daily run is capped at 5 GB, so it catches up a pause
of about four days by itself. For a longer one, backfill from the watermark (see
`raw.ingest_watermarks`) to the current day with `python -m ingest.backfill --chain avalanche`;
the window joins the watermark, so it moves forward.
