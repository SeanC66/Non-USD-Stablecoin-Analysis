---
title: Growth since launch
sidebar_position: 4
---

How fast have the newly regulated issuers grown? This page lines each coin up by days since its public launch, so a coin that launched later isn't judged against one with a head start. Supply is in CAD, converted with the Bank of Canada's daily rates, across all chains.

```sql launch_assets
-- in_launch_comparison in seeds/assets.csv picks the coins; each needs a
-- public_launch_date (a dbt test checks).
select asset_symbol, asset_name, peg_currency, cast(public_launch_date as date) as public_launch_date
from marts.assets
where in_launch_comparison
    and on_dashboard
```

```sql launch_growth
-- The clock starts at the public launch date, never at the first on-chain
-- event: CADD has pre-launch activity from 2026-02-26. in_comparable_series
-- leaves out days that would show a change of source as growth (JPYC before
-- 2026-07-22, when DefiLlama began subtracting its issuer's treasury).
select
    date_diff('day', a.public_launch_date, cast(s.supply_date as date)) as days_since_launch,
    s.asset_symbol,
    cast(s.supply_date as date) as supply_date,
    s.supply_cad
from marts.daily_supply as s
inner join ${launch_assets} as a
    on s.asset_symbol = a.asset_symbol
where s.in_comparable_series
    and cast(s.supply_date as date) >= a.public_launch_date
order by days_since_launch, s.asset_symbol
```

```sql launch_milestones
with by_asset as (
    select
        asset_symbol,
        min(days_since_launch) as first_day_shown,
        max(days_since_launch) as latest_day,
        max(case when days_since_launch = 30 then supply_cad end) as day_30,
        max(case when days_since_launch = 90 then supply_cad end) as day_90,
        max(case when days_since_launch = 180 then supply_cad end) as day_180,
        max(case when days_since_launch = 365 then supply_cad end) as day_365,
        arg_max(supply_cad, days_since_launch) as latest_cad
    from ${launch_growth}
    group by asset_symbol
)

select
    a.asset_symbol,
    a.peg_currency,
    a.public_launch_date,
    b.first_day_shown,
    b.day_30,
    b.day_90,
    b.day_180,
    b.day_365,
    b.latest_day,
    b.latest_cad
from ${launch_assets} as a
left join by_asset as b
    on a.asset_symbol = b.asset_symbol
order by a.public_launch_date
```

<LineChart
    data={launch_growth}
    x=days_since_launch
    y=supply_cad
    series=asset_symbol
    yFmt="#,##0"
    xAxisTitle="Days since public launch"
    title="Supply across all chains (CAD) by days since launch"
/>

<DataTable data={launch_milestones}>
    <Column id=asset_symbol title="Asset"/>
    <Column id=peg_currency title="Currency"/>
    <Column id=public_launch_date title="Public launch"/>
    <Column id=first_day_shown title="First day shown"/>
    <Column id=day_30 title="Day 30 (CAD)" fmt="#,##0"/>
    <Column id=day_90 title="Day 90 (CAD)" fmt="#,##0"/>
    <Column id=day_180 title="Day 180 (CAD)" fmt="#,##0"/>
    <Column id=day_365 title="Day 365 (CAD)" fmt="#,##0"/>
    <Column id=latest_day title="Latest day"/>
    <Column id=latest_cad title="Latest (CAD)" fmt="#,##0"/>
</DataTable>

Blank cells are days before a coin's series starts or after today.

## Where each line starts

- **CADD** launched on 2026-05-04, approved by Alberta's Treasury Board and Finance. Its contract was active from 2026-02-26; that pre-launch activity is left out, so the clock starts at the launch date.
- **QCAD** launched with its final prospectus on 2025-11-20, but its first token was minted on 2026-02-11, so its line starts on day 83. There was no QCAD to count before then, so nothing is missing.
- **JPYC** launched as an electronic payment instrument on 2025-10-27. Its line starts on 2026-07-22 (day 268). Before that, DefiLlama counted the issuer's pre-minted treasury wallets as circulating, which overstates supply about 2×, and we don't load the chains that hold most of it (Polygon and Kaia). See [Data notes](/data-notes#jpyc).

JPYC is converted from yen and CADD and QCAD are already in CAD, so exchange-rate moves shift JPYC's line slightly even when its yen supply is flat.
