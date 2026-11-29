-- One row per asset per day: how much of the asset's supply sits on chains
-- where we load transfers, so activity figures can say what share of the coin
-- they describe ("activity covers 49% of AUDD's supply").
--
-- A chain counts from the first day we have a transfer for the asset there,
-- not from when the contract was deployed: Avalanche history starts at
-- 2025-10-27 by design (#35), so EURC's earlier Avalanche supply is uncovered.
-- Only days with a DefiLlama all-chains total have rows; for assets it doesn't
-- list (BRZ, QCAD_LEGACY) we don't know the other chains.

with daily_supply as (
    select * from {{ ref('mart_daily_supply') }}
    where supply_source = 'defillama_all_chains'
),

chain_supply as (
    select * from {{ ref('mart_daily_chain_supply') }}
),

transfers as (
    select * from {{ ref('int_token_transfers') }}
    where asset_symbol is not null
),

loaded_chains as (
    select asset_symbol, chain, min(block_date) as first_loaded_date
    from transfers
    group by asset_symbol, chain
),

-- mart_daily_chain_supply capitalises chains as DefiLlama does (Ethereum,
-- Base, Avalanche); int_token_transfers uses lower case.
covered as (
    select
        cs.supply_date,
        cs.asset_symbol,
        sum(cs.supply_native) as covered_supply_native,
        string_agg(cs.chain, ', ' order by cs.chain) as covered_chains
    from chain_supply as cs
    inner join loaded_chains as lc
        on cs.asset_symbol = lc.asset_symbol
        and lower(cs.chain) = lc.chain
        and cs.supply_date >= lc.first_loaded_date
    group by cs.supply_date, cs.asset_symbol
)

select
    ds.supply_date,
    ds.asset_symbol,
    ds.cohort,
    ds.supply_native as total_supply_native,
    coalesce(c.covered_supply_native, 0) as covered_supply_native,
    safe_divide(coalesce(c.covered_supply_native, 0), ds.supply_native) as coverage_share,
    c.covered_chains
from daily_supply as ds
left join covered as c
    on ds.asset_symbol = c.asset_symbol
    and ds.supply_date = c.supply_date
