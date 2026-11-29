import os
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from ingest import base, evm_logs
from ingest.evm_logs import (
    TRANSFER_TOPIC,
    chain_contracts,
    next_watermark,
    render_sql,
    run,
    run_window,
    start_timestamp,
)

NOW = datetime(2026, 12, 2, 11, 17, tzinfo=timezone.utc)
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)
EURC = "0xc891eb4cbdeff6e073e859e987815ed1505c2acd"


def code_only(sql: str) -> str:
    return "\n".join(line.split("--")[0] for line in sql.splitlines())


# --- SQL rendering ---------------------------------------------------------


def test_window_bounds_are_literals_on_both_tables():
    # Literal bounds let the dry-run estimate prune partitions (PR #9).
    sql = code_only(render_sql("avalanche", START, END))
    assert "MERGE" not in sql and "DECLARE" not in sql
    assert sql.count("block_timestamp >= TIMESTAMP '2026-01-01 00:00:00.000000+00'") == 2
    assert sql.count("block_timestamp < TIMESTAMP '2026-12-01 00:00:00.000000+00'") == 2
    assert "NOT EXISTS" in sql and "@contracts" in sql
    assert "@start" not in sql and "@end" not in sql


def test_reads_the_chain_logs_view_and_tags_rows():
    sql = render_sql("avalanche", START, END)
    assert "`bigquery-public-data.goog_blockchain_avalanche_contract_chain_us.logs`" in sql
    assert f"INSERT INTO `{evm_logs.PROJECT}.{evm_logs.RAW_DATASET}.evm_token_transfers`" in sql
    assert "'avalanche' AS chain" in sql
    assert "t.chain = 'avalanche'" in sql  # dedup is per chain


def test_keeps_only_three_topic_transfers():
    # ERC-721 Transfer shares topic0 but has a fourth topic: skip it.
    sql = code_only(render_sql("avalanche", START, END))
    assert "ARRAY_LENGTH(s.topics) = 3" in sql
    assert f"LOWER(s.topics[SAFE_OFFSET(0)]) = '{TRANSFER_TOPIC}'" in sql
    assert "s.removed IS NOT TRUE" in sql


def test_value_regex_survives_formatting():
    # str.format turns {{64}} into {64}; a stray brace would break the regex.
    assert r"r'^0x[0-9a-fA-F]{64}$'" in render_sql("avalanche", START, END)


def test_rejects_empty_window_and_unknown_chain():
    with pytest.raises(ValueError, match="before"):
        render_sql("avalanche", END, START)
    with pytest.raises(ValueError, match="unknown chain"):
        render_sql("polygon", START, END)


def test_contracts_come_from_the_seed():
    assert chain_contracts("avalanche") == [
        "0xb2f85b7ab3c2b6f62df06de6ae7d09c010a5096e",
        "0xc891eb4cbdeff6e073e859e987815ed1505c2acd",
        "0xe7c3d8c9a439fede00d2600032d5db0be71c3c29",
    ]
    assert chain_contracts("avalanche", ["EURC"]) == [EURC]
    with pytest.raises(ValueError, match="CADC"):
        chain_contracts("avalanche", ["CADC"])


# --- watermark -------------------------------------------------------------


def test_daily_start_is_watermark_minus_lookback():
    wm = NOW - timedelta(days=1)
    assert start_timestamp(wm, 6, "avalanche", NOW) == wm - timedelta(hours=6)


def test_refuses_without_a_watermark():
    with pytest.raises(RuntimeError, match="ingest.backfill --chain avalanche"):
        start_timestamp(None, 6, "avalanche", NOW)


def test_refuses_stale_watermark():
    with pytest.raises(RuntimeError, match="30 days"):
        start_timestamp(NOW - timedelta(days=31), 6, "avalanche", NOW)


def test_first_window_sets_watermark():
    assert next_watermark(None, START, END) == END


def test_contiguous_window_advances_watermark():
    assert next_watermark(END, END - timedelta(hours=6), NOW) == NOW


def test_older_backfill_never_moves_watermark_back():
    # The January backfill (2025-10-27 -> 2026-01-01) runs after the daily load.
    assert next_watermark(NOW, datetime(2023, 2, 28, tzinfo=timezone.utc), START) is None


def test_window_after_a_gap_does_not_advance():
    assert next_watermark(START, START + timedelta(days=2), END) is None


# --- run with a fake client ------------------------------------------------


class FakeJob:
    def __init__(self, rows=(), affected=None, billed=0, processed=0):
        self._rows = list(rows)
        self.num_dml_affected_rows = affected
        self.total_bytes_billed = billed
        self.total_bytes_processed = processed
        self.job_id = "job_fake"

    def result(self):
        return iter(self._rows)


class FakeClient:
    def __init__(self, watermark=None):
        self.watermark = watermark
        self.queries = []
        self.tables = []

    def create_table(self, table, exists_ok=False):
        self.tables.append(table.table_id)

    def query(self, sql, job_config=None):
        self.queries.append((sql, job_config))
        if "MAX(scanned_to)" in sql:
            return FakeJob([SimpleNamespace(scanned_to=self.watermark)])
        if sql.lstrip().startswith("MERGE"):
            params = {p.name: p.value for p in job_config.query_parameters}
            self.watermark = params["scanned_to"]
            return FakeJob(affected=1)
        if job_config.dry_run:
            return FakeJob(processed=930_000_000)
        return FakeJob(affected=42, billed=1_860_000_000)

    def inserts(self):
        return [(s, c) for s, c in self.queries if "INSERT INTO" in s]


def test_daily_run_scans_from_watermark_to_now_and_advances():
    wm = datetime(2026, 12, 1, 11, 17, tzinfo=timezone.utc)
    client = FakeClient(watermark=wm)
    summary = run(client, "avalanche", lookback_hours=6, now=NOW)
    [(sql, config)] = client.inserts()
    assert "TIMESTAMP '2026-12-01 05:17:00.000000+00'" in sql
    assert "TIMESTAMP '2026-12-02 11:17:00.000000+00'" in sql
    assert config.maximum_bytes_billed == evm_logs.CHAINS["avalanche"].daily_max_bytes
    assert summary["rows_inserted"] == 42 and summary["gb_billed"] == 1.86
    assert client.watermark == NOW
    assert {"evm_token_transfers", "ingest_watermarks"} <= set(client.tables)


def test_daily_run_without_backfill_scans_nothing():
    client = FakeClient(watermark=None)
    with pytest.raises(RuntimeError, match="watermark"):
        run(client, "avalanche", now=NOW)
    assert client.inserts() == []


def test_dry_run_bills_nothing_and_keeps_watermark():
    client = FakeClient(watermark=None)
    summary = run_window(client, "avalanche", START, END, max_bytes=None, dry_run=True)
    [(_, config)] = client.inserts()
    assert config.dry_run is True
    assert summary["gb_estimated"] == 0.93
    assert client.watermark is None


def test_real_backfill_needs_a_cap():
    with pytest.raises(ValueError, match="cap"):
        run_window(FakeClient(), "avalanche", START, END, max_bytes=None)


def test_first_backfill_sets_watermark_to_window_end():
    client = FakeClient(watermark=None)
    run_window(client, "avalanche", START, END, max_bytes=800_000_000_000)
    assert client.watermark == END


def test_asset_subset_backfill_leaves_watermark():
    client = FakeClient(watermark=None)
    summary = run_window(client, "avalanche", START, END, max_bytes=10**12, assets=["EURC"])
    assert client.watermark is None
    assert "unchanged" in summary["watermark"]


# --- decoding, checked against BigQuery (opt-in, bills 0 bytes) -------------

SENDER = "0x000000000000000000000000" + "ab" * 20
RECEIVER = "0x000000000000000000000000" + "CD" * 20  # upper case must be lowered
VECTORS = [
    # (topics, data, decoded value or None)
    ([TRANSFER_TOPIC, SENDER, RECEIVER], "0x" + f"{1_000_000:064x}", "1000000"),
    ([TRANSFER_TOPIC, SENDER, RECEIVER], "0x" + f"{10**27:064x}", str(10**27)),
    ([TRANSFER_TOPIC, SENDER, RECEIVER], "0x" + f"{2**128 - 1:064x}", str(2**128 - 1)),  # largest exact value
    ([TRANSFER_TOPIC, SENDER, RECEIVER], "0x" + f"{2**128:064x}", None),  # beyond BIGNUMERIC: null, caught by dbt
    ([TRANSFER_TOPIC, SENDER, RECEIVER, "0x" + f"{7:064x}"], "0x", "skip"),  # ERC-721
    (["0x" + "11" * 32, SENDER, RECEIVER], "0x" + f"{5:064x}", "skip"),  # another event
]


def _decode_query() -> str:
    """The rendered transfers CTE, reading literal logs instead of the public view."""
    sql = render_sql("avalanche", START, END)
    cte = sql[sql.index("WITH transfers AS (") : sql.index("\nSELECT\n  'avalanche' AS chain")]
    cte = cte.replace(f"`{evm_logs.CHAINS['avalanche'].logs_table}`", "logs")
    rows = []
    for i, (topics, data, _) in enumerate(VECTORS):
        topic_list = ", ".join(f"'{t}'" for t in topics)
        rows.append(
            f"STRUCT('{EURC.upper()}' AS address, [{topic_list}] AS topics, '{data}' AS data, "
            f"'0xAA{i:02d}' AS transaction_hash, {i} AS log_index, 100 AS block_number, "
            f"TIMESTAMP '2026-06-01' AS block_timestamp, FALSE AS removed)"
        )
    logs = "logs AS (SELECT * FROM UNNEST([" + ", ".join(rows) + "]))"
    return cte.replace("WITH transfers AS (", f"WITH {logs},\ntransfers AS (", 1) + "\nSELECT * FROM transfers ORDER BY log_index"


def test_decode_query_shape():
    query = _decode_query()
    assert "bigquery-public-data" not in query  # never touches the public view
    assert re.search(r"FROM logs AS s", query)


@pytest.mark.skipif(not os.environ.get("BQ_INTEGRATION"), reason="set BQ_INTEGRATION=1 to run against BigQuery (0 bytes)")
def test_sql_decoding_matches_the_rpc_decoder():
    from google.cloud import bigquery

    from ingest import bq as bqh

    params = [bigquery.ArrayQueryParameter("contracts", "STRING", [EURC])]
    rows = {r.log_index: r for r in bqh.run_query(bqh.client(), _decode_query(), params=params, max_bytes=10**7).result()}
    for i, (topics, data, expected) in enumerate(VECTORS):
        if expected == "skip":
            assert i not in rows
            continue
        reference = base.decode_transfer(
            {"address": EURC, "topics": topics, "data": data, "transactionHash": f"0xaa{i:02d}", "logIndex": hex(i), "blockNumber": "0x64"}
        )
        row = rows[i]
        assert row.token_address == EURC
        assert row.from_address == reference["from_address"] == "0x" + "ab" * 20
        assert row.to_address == reference["to_address"] == "0x" + "cd" * 20
        assert row.value == expected
        if expected is not None:
            assert row.value == reference["value"]
