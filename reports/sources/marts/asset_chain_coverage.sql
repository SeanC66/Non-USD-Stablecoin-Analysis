select
    supply_date,
    asset_symbol,
    cohort,
    cast(total_supply_native as float64) as total_supply_native,
    cast(covered_supply_native as float64) as covered_supply_native,
    cast(coverage_share as float64) as coverage_share,
    covered_chains
from `crypto-504119.marts.mart_asset_chain_coverage`
