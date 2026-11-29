---
title: Versus non-USD peers
sidebar_position: 2
---

How the Canadian coins compare with the other non-USD stablecoins we track. A7A5 is left out: it's a sanctions case study, not a peer.

```sql peer_assets
-- Canadian coins and non-USD benchmarks from seeds/assets.csv, so a new
-- benchmark appears here without editing this page.
select asset_symbol
from marts.assets
where cohort in ('canadian', 'benchmark')
    and on_dashboard
```

```sql peer_supply
-- in_comparable_series leaves out days on the far side of a change of source
-- or method, so it doesn't look like growth (see Data notes).
select supply_date, asset_symbol, supply_cad
from marts.daily_supply
where asset_symbol in (select asset_symbol from ${peer_assets})
    and in_comparable_series
    and supply_cad > 0
order by supply_date
```

```sql peer_activity
-- Log axes can't show zero, so quiet weeks appear as gaps.
select activity_week, asset_symbol, active_addresses
from marts.weekly_activity
where asset_symbol in (select asset_symbol from ${peer_assets})
    and days_in_week = 7
    and not is_pre_launch
    and active_addresses > 0
order by activity_week
```

```sql peer_table
with last_full_week as (
    select max(activity_week) as activity_week
    from marts.weekly_activity
    where days_in_week = 7
)

select
    s.asset_symbol as asset,
    s.cohort,
    s.supply_cad,
    c.coverage_share,
    w.active_addresses,
    w.transfers
from marts.daily_supply as s
inner join marts.weekly_activity as w
    on s.asset_symbol = w.asset_symbol
inner join last_full_week as lfw
    on w.activity_week = lfw.activity_week
left join marts.asset_chain_coverage as c
    on s.asset_symbol = c.asset_symbol
    and s.supply_date = c.supply_date
where s.asset_symbol in (select asset_symbol from ${peer_assets})
    and s.supply_date = (select max(supply_date) from marts.daily_supply)
order by s.supply_cad desc
```

## Latest figures

<DataTable data={peer_table}>
    <Column id=asset/>
    <Column id=cohort/>
    <Column id=supply_cad title="Supply (CAD)" fmt="#,##0"/>
    <Column id=coverage_share title="Supply on chains we load" fmt="0%"/>
    <Column id=active_addresses title="Active addresses, last full week" fmt="#,##0"/>
    <Column id=transfers title="Transfers, last full week" fmt="#,##0"/>
</DataTable>

Supply covers all chains, except BRZ, which is Ethereum only (DefiLlama doesn't list it, so its coverage is blank). Activity only counts the chains we load transfers for. "Supply on chains we load" is the share of each coin those chains hold, so a low share means the activity figures understate the coin. See [Data notes](/data-notes#coverage).

## Supply

<LineChart
    data={peer_supply}
    x=supply_date
    y=supply_cad
    series=asset_symbol
    yLog={true}
    yFmt="#,##0"
    title="Supply in CAD (log scale)"
/>

The scale is logarithmic because EURC is hundreds of times larger than the Canadian coins: each gridline is 10 times the one below.

## Active addresses

<LineChart
    data={peer_activity}
    x=activity_week
    y=active_addresses
    series=asset_symbol
    yLog={true}
    yFmt="#,##0"
    title="Weekly active addresses on chains we load (log scale)"
/>
