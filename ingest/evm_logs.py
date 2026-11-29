"""EVM chain transfers decoded from the raw `logs` views in BigQuery's
goog_blockchain_* public datasets (#35). Avalanche C-chain only for now:
Polygon and Arbitrum cost too much on this route (reports/pages/data-notes.md).

    python -m ingest avalanche                                   # daily load
    python -m ingest.evm_logs --chain avalanche --dry-run        # estimate the next daily load
    python -m ingest.backfill --chain avalanche --start ... --end ... --dry-run

Every chain writes to one table, raw.evm_token_transfers, with a `chain`
column. Progress is tracked per chain in raw.ingest_watermarks as the end of
the last window scanned, not the newest transfer: a sparse token would
otherwise drag the start of every daily scan back to its last transfer.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.cloud import bigquery

from ingest import bq as bqh
from ingest.config import JOB_LABELS, PROJECT, RAW_DATASET, load_contracts, table_id

log = logging.getLogger(__name__)

SQL_PATH = Path(__file__).parent / "sql" / "evm_logs_insert.sql"
TABLE = "evm_token_transfers"
WATERMARK_TABLE = "ingest_watermarks"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

# Beyond this gap, catching up should be a deliberate backfill, not the daily job.
MAX_STALENESS = timedelta(days=30)

# The watermark is the end of the last scanned window, so the overlap only has
# to cover rows that land in the public dataset late. Six hours keeps a daily
# run (11:17 UTC) inside two daily partitions; 24 hours would reach a third.
DEFAULT_LOOKBACK_HOURS = 6


@dataclass(frozen=True)
class ChainSource:
    logs_table: str
    # Cap for the daily load, checked against BigQuery's estimate.
    daily_max_bytes: int


CHAINS = {
    # One day of logs is ~0.93 GB whatever the filter (#35, Step A). 5 GB allows
    # a few days of catch-up and blocks anything that should be a backfill.
    "avalanche": ChainSource(
        logs_table="bigquery-public-data.goog_blockchain_avalanche_contract_chain_us.logs",
        daily_max_bytes=5_000_000_000,
    ),
}

SCHEMA = [
    bigquery.SchemaField("chain", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("token_address", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("from_address", "STRING"),
    bigquery.SchemaField("to_address", "STRING"),
    bigquery.SchemaField("value", "STRING", description="Raw integer amount; scale by contract decimals"),
    bigquery.SchemaField("transaction_hash", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("log_index", "INT64", mode="REQUIRED"),
    bigquery.SchemaField("block_number", "INT64", mode="REQUIRED"),
    bigquery.SchemaField("block_timestamp", "TIMESTAMP", mode="REQUIRED"),
    bigquery.SchemaField("_loaded_at", "TIMESTAMP"),
]

WATERMARK_SCHEMA = [
    bigquery.SchemaField("chain", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("scanned_to", "TIMESTAMP", mode="REQUIRED", description="Exclusive end of the scanned range"),
    bigquery.SchemaField("updated_at", "TIMESTAMP"),
]


def timestamp_literal(ts: datetime) -> str:
    """A BigQuery TIMESTAMP literal. Partition pruning in the cost estimate
    needs a constant; the value comes from our own table or the CLI."""
    return f"TIMESTAMP '{ts.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f')}+00'"


def chain_source(chain: str) -> ChainSource:
    if chain not in CHAINS:
        raise ValueError(f"unknown chain {chain!r}; known: {', '.join(sorted(CHAINS))}")
    return CHAINS[chain]


def render_sql(chain: str, start: datetime, end: datetime) -> str:
    if start >= end:
        raise ValueError(f"start {start.isoformat()} must be before end {end.isoformat()}")
    return SQL_PATH.read_text().format(
        project=PROJECT,
        dataset=RAW_DATASET,
        logs_table=chain_source(chain).logs_table,
        chain=chain,
        transfer_topic=TRANSFER_TOPIC,
        start_ts=timestamp_literal(start),
        end_ts=timestamp_literal(end),
    )


def chain_contracts(chain: str, assets: list[str] | None = None) -> list[str]:
    """Seeded addresses for a chain, optionally narrowed to some asset symbols.
    Fails loudly on a chain or symbol with no seed rows instead of scanning
    the window for nothing."""
    seeded = load_contracts(chain=chain)
    if assets:
        unknown = sorted(set(assets) - {c.asset_symbol for c in seeded})
        if unknown:
            raise ValueError(f"no {chain} contracts seeded for {', '.join(unknown)}")
        seeded = [c for c in seeded if c.asset_symbol in assets]
    if not seeded:
        raise ValueError(f"no contracts seeded for chain {chain}")
    return sorted({c.address for c in seeded})


def start_timestamp(watermark: datetime | None, lookback_hours: int, chain: str, now: datetime) -> datetime:
    """Where the daily scan begins: the watermark minus an overlap window.

    Refuses when the chain has never been backfilled or is too far behind,
    because either would make the daily job scan months of logs.
    """
    if watermark is None:
        raise RuntimeError(
            f"No {chain} watermark in {WATERMARK_TABLE}. Run `python -m ingest.backfill --chain {chain}` first."
        )
    if watermark < now - MAX_STALENESS:
        raise RuntimeError(
            f"{chain} watermark {watermark.isoformat()} is more than {MAX_STALENESS.days} days old. "
            "Backfill the gap deliberately instead of letting the daily job scan it."
        )
    return watermark - timedelta(hours=lookback_hours)


def next_watermark(current: datetime | None, start: datetime, end: datetime) -> datetime | None:
    """The watermark after scanning [start, end), or None to leave it as is.

    It only moves forward, and only when the window joins the range already
    scanned, so a backfill of a later window can't mark a gap as done. The
    first window ever scanned sets it.
    """
    if current is None:
        return end
    if start <= current < end:
        return end
    return None


def ensure_tables(client: bigquery.Client) -> None:
    bqh.ensure_table(
        client,
        TABLE,
        SCHEMA,
        partition_field="block_timestamp",
        cluster_fields=["chain", "token_address"],
        description="ERC-20 Transfer events for tracked contracts on EVM chains, decoded from public BigQuery logs.",
    )
    bqh.ensure_table(
        client,
        WATERMARK_TABLE,
        WATERMARK_SCHEMA,
        description="Per-chain end of the last scanned window (exclusive), for log-based loaders.",
    )


def get_watermark(client: bigquery.Client, chain: str) -> datetime | None:
    sql = f"SELECT MAX(scanned_to) AS scanned_to FROM `{table_id(WATERMARK_TABLE)}` WHERE chain = @chain"
    params = [bigquery.ScalarQueryParameter("chain", "STRING", chain)]
    return next(iter(bqh.run_query(client, sql, params=params, source=chain).result())).scanned_to


def set_watermark(client: bigquery.Client, chain: str, scanned_to: datetime) -> None:
    sql = f"""
        MERGE `{table_id(WATERMARK_TABLE)}` t
        USING (SELECT @chain AS chain, @scanned_to AS scanned_to) s
        ON t.chain = s.chain
        WHEN MATCHED THEN UPDATE SET scanned_to = s.scanned_to, updated_at = CURRENT_TIMESTAMP()
        WHEN NOT MATCHED THEN INSERT (chain, scanned_to, updated_at) VALUES (s.chain, s.scanned_to, CURRENT_TIMESTAMP())
    """
    params = [
        bigquery.ScalarQueryParameter("chain", "STRING", chain),
        bigquery.ScalarQueryParameter("scanned_to", "TIMESTAMP", scanned_to),
    ]
    bqh.run_query(client, sql, params=params, source=chain)


def run_window(
    client: bigquery.Client,
    chain: str,
    start: datetime,
    end: datetime,
    max_bytes: int | None,
    dry_run: bool = False,
    assets: list[str] | None = None,
) -> dict:
    """Load [start, end) for a chain, or estimate it with dry_run. A real run
    needs a bytes cap and advances the watermark when the window joins it."""
    contracts = chain_contracts(chain, assets)
    sql = render_sql(chain, start, end)
    ensure_tables(client)  # free; the INSERT, even as a dry run, needs its target
    params = [bigquery.ArrayQueryParameter("contracts", "STRING", contracts)]
    summary = {"chain": chain, "start_ts": start.isoformat(), "end_ts": end.isoformat(), "contracts": contracts}
    if dry_run:
        config = bigquery.QueryJobConfig(
            query_parameters=params, dry_run=True, use_query_cache=False, labels={**JOB_LABELS, "source": chain}
        )
        job = client.query(sql, job_config=config)
        summary["gb_estimated"] = round((job.total_bytes_processed or 0) / 1e9, 2)
        summary["tib_estimated"] = round((job.total_bytes_processed or 0) / 2**40, 4)
        log.info("%s dry run: %s", chain, summary)
        return summary
    if not max_bytes:
        raise ValueError("a real run needs a bytes cap")
    job = bqh.run_query(client, sql, params=params, max_bytes=max_bytes, source=chain)
    summary["rows_inserted"] = job.num_dml_affected_rows or 0
    summary["gb_billed"] = round((job.total_bytes_billed or 0) / 1e9, 2)
    summary["job_id"] = job.job_id
    if assets:
        # Only some contracts were scanned, so the window isn't done for the chain.
        summary["watermark"] = "unchanged (asset subset)"
    else:
        current = get_watermark(client, chain)
        new = next_watermark(current, start, end)
        if new is not None:
            set_watermark(client, chain, new)
        elif current is not None and start > current:
            log.warning("%s: window starts after the watermark %s; left unchanged", chain, current.isoformat())
        summary["watermark"] = (new or current).isoformat() if (new or current) else None
    log.info("%s: %s", chain, summary)
    return summary


def daily_window(client: bigquery.Client, chain: str, lookback_hours: int, now: datetime) -> tuple[datetime, datetime]:
    return start_timestamp(get_watermark(client, chain), lookback_hours, chain, now), now


def run(
    client: bigquery.Client,
    chain: str,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict:
    """The daily load: from the watermark minus the overlap up to now."""
    source = chain_source(chain)
    ensure_tables(client)
    start, end = daily_window(client, chain, lookback_hours, now or datetime.now(timezone.utc))
    return run_window(client, chain, start, end, max_bytes=source.daily_max_bytes, dry_run=dry_run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingest.evm_logs", description="Estimate or run a daily EVM load")
    parser.add_argument("--chain", required=True, choices=sorted(CHAINS))
    parser.add_argument("--lookback-hours", type=int, default=DEFAULT_LOOKBACK_HOURS)
    parser.add_argument("--dry-run", action="store_true", help="print the estimate; bills nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    print(run(bqh.client(), args.chain, lookback_hours=args.lookback_hours, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
