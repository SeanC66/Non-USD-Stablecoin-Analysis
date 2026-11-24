-- One row per ERC-20 Transfer event on Avalanche C-chain, labelled with its
-- asset from the contract registry and scaled to a human-readable amount.
-- Same shape and rules as stg_ethereum__token_transfers; the raw rows come
-- from raw.evm_token_transfers, which holds every log-based chain (#35).
--
-- Until the first Avalanche load creates raw.evm_token_transfers (December
-- 2026, see backfill/README.md), this model returns no rows instead of
-- failing, so the daily dbt build stays green before the loader is switched on.

{%- set raw_transfers = source('raw', 'evm_token_transfers') %}
{%- set raw_exists = true %}
{%- if execute %}
    {%- set raw_exists = load_relation(raw_transfers) is not none %}
{%- endif %}

with transfers as (
    {% if raw_exists %}
    select * from {{ raw_transfers }}
    where chain = 'avalanche'
    {% else %}
    select
        cast(null as string) as token_address,
        cast(null as string) as from_address,
        cast(null as string) as to_address,
        cast(null as string) as value,
        cast(null as string) as transaction_hash,
        cast(null as int64) as log_index,
        cast(null as int64) as block_number,
        cast(null as timestamp) as block_timestamp
    from unnest([1])
    where false
    {% endif %}
),

contracts as (
    select * from {{ ref('token_contracts') }}
    where chain = 'avalanche'
)

select
    'avalanche' as chain,
    tc.asset_symbol,
    att.token_address as contract_address,
    tc.contract_role,
    tc.counts_toward_supply,
    att.transaction_hash,
    att.log_index,
    att.block_number,
    att.block_timestamp,
    date(att.block_timestamp) as block_date,
    att.from_address,
    att.to_address,
    -- value is a STRING because 18-decimal amounts overflow INT64. Keep the
    -- divisor BIGNUMERIC too: pow(10, n) returns FLOAT64, which would turn
    -- the result back into a float and drop digits.
    safe_cast(att.value as bignumeric) / pow(cast(10 as bignumeric), tc.decimals) as amount,
    case
        when att.from_address = '0x0000000000000000000000000000000000000000' then 'mint'
        when att.to_address   = '0x0000000000000000000000000000000000000000' then 'burn'
        else 'transfer'
    end as transfer_type

from transfers as att

left join contracts as tc
    on att.token_address = tc.contract_address
