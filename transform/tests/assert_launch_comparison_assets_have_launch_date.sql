-- The growth-since-launch page counts days from public_launch_date, so every
-- asset on it needs one.
select asset_symbol
from {{ ref('assets') }}
where in_launch_comparison
    and public_launch_date is null
