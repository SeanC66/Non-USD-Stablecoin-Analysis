-- Load ERC-20 Transfer events for registered contracts from a chain's raw
-- `logs` view (Google's goog_blockchain_* public datasets), decoded in SQL.
-- Used by both the daily load and the backfill (ingest/evm_logs.py).
--
-- Rendered by ingest/evm_logs.py:
--   {{logs_table}}            the chain's public logs view
--   {{chain}}                 chain name written to every row, e.g. avalanche
--   {{start_ts}}, {{end_ts}}  TIMESTAMP literals, half-open window [start, end)
--   @contracts              ARRAY<STRING> parameter: the chain's addresses in seeds/token_contracts.csv
--
-- Cost: the logs view is partitioned by day on block_timestamp, and
-- clustering on address does not reduce the bill (#35, Step A), so the cost
-- depends on the date range only. The window bounds must be literals: with
-- query parameters the dry-run estimate cannot prune partitions and prices
-- the whole view (the lesson from PR #9). INSERT ... NOT EXISTS, not MERGE,
-- for the same reason as ingest/sql/ethereum_incremental.sql.
--
-- Decoding: an ERC-20 Transfer has exactly three topics (signature, from,
-- to) and the amount as one 32-byte word in `data`. ERC-721 transfers share
-- the signature but index the token id as a fourth topic, so they are
-- skipped. `value` is a decimal STRING, like the Ethereum raw table, because
-- 18-decimal amounts overflow INT64. It is built from the low 128 bits in
-- BIGNUMERIC, which is exact there; a word at or above 2^128 (no real
-- transfer of these tokens comes close) or malformed data gives NULL, which
-- the staging not_null test on amount catches.
--
-- Logs the view marks `removed` (orphaned off the main chain) are skipped.
-- Avalanche finalises on acceptance so there should be none, but the filter
-- costs only ~0.2% of a scan (1.7 GB of the 2023-02-28 to 2026-01-01 window).
--
-- Idempotency: NOT EXISTS skips any (chain, transaction_hash, log_index)
-- already loaded, so overlapping windows and reruns never duplicate rows.

INSERT INTO `{project}.{dataset}.evm_token_transfers`
  (chain, token_address, from_address, to_address, value, transaction_hash, log_index, block_number, block_timestamp, _loaded_at)
WITH transfers AS (
  SELECT
    LOWER(s.address) AS token_address,
    LOWER(CONCAT('0x', SUBSTR(s.topics[SAFE_OFFSET(1)], -40))) AS from_address,
    LOWER(CONCAT('0x', SUBSTR(s.topics[SAFE_OFFSET(2)], -40))) AS to_address,
    CASE
      WHEN NOT REGEXP_CONTAINS(s.data, r'^0x[0-9a-fA-F]{{64}}$') THEN NULL
      WHEN SUBSTR(s.data, 3, 32) != REPEAT('0', 32) THEN NULL
      ELSE CAST((
        SELECT SUM(
          CAST(SAFE_CAST(CONCAT('0x', SUBSTR(s.data, 35 + 8 * i, 8)) AS INT64) AS BIGNUMERIC)
          * POW(CAST(2 AS BIGNUMERIC), 32 * (3 - i))
        )
        FROM UNNEST(GENERATE_ARRAY(0, 3)) AS i
      ) AS STRING)
    END AS value,
    LOWER(s.transaction_hash) AS transaction_hash,
    s.log_index,
    s.block_number,
    s.block_timestamp
  FROM `{logs_table}` AS s
  WHERE s.block_timestamp >= {start_ts}
    AND s.block_timestamp < {end_ts}
    AND LOWER(s.address) IN UNNEST(@contracts)
    AND ARRAY_LENGTH(s.topics) = 3
    AND LOWER(s.topics[SAFE_OFFSET(0)]) = '{transfer_topic}'
    AND s.removed IS NOT TRUE
)
SELECT
  '{chain}' AS chain,
  s.token_address,
  s.from_address,
  s.to_address,
  s.value,
  s.transaction_hash,
  s.log_index,
  s.block_number,
  s.block_timestamp,
  CURRENT_TIMESTAMP() AS _loaded_at
FROM transfers AS s
WHERE NOT EXISTS (
  SELECT 1
  FROM `{project}.{dataset}.evm_token_transfers` AS t
  WHERE t.block_timestamp >= {start_ts}  -- only the window's partitions of our table
    AND t.block_timestamp < {end_ts}
    AND t.chain = '{chain}'
    AND t.transaction_hash = s.transaction_hash
    AND t.log_index = s.log_index
)
QUALIFY ROW_NUMBER() OVER (PARTITION BY s.transaction_hash, s.log_index ORDER BY s.block_number) = 1
