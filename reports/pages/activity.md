---
title: Activity
sidebar_position: 3
---

Supply shows how much exists. Activity shows whether anyone is using it. Figures count the chains we load transfers for (Ethereum, Base and Avalanche, depending on the coin), in full weeks from Monday to Sunday, and CADD's start at its public launch.

```sql asset_list
select distinct w.asset_symbol
from marts.weekly_activity as w
inner join marts.assets as a
    on w.asset_symbol = a.asset_symbol
where a.on_dashboard
order by w.asset_symbol
```

```sql canadian_assets
select asset_symbol
from marts.assets
where cohort = 'canadian'
    and on_dashboard
```

```sql canadian_coverage
select asset_symbol, coverage_share, covered_chains
from marts.asset_chain_coverage
where asset_symbol in (select asset_symbol from ${canadian_assets})
    and supply_date = (select max(supply_date) from marts.asset_chain_coverage)
order by asset_symbol
```

```sql asset_coverage
select coverage_share, covered_chains
from marts.asset_chain_coverage
where asset_symbol = '${inputs.asset.value}'
    and supply_date = (select max(supply_date) from marts.asset_chain_coverage)
```

```sql canadian_weekly
select activity_week, asset_symbol, active_addresses, transfers
from marts.weekly_activity
where asset_symbol in (select asset_symbol from ${canadian_assets})
    and days_in_week = 7
    and not is_pre_launch
    and activity_week >= '2026-05-04'
order by activity_week
```

```sql asset_weekly
select activity_week, active_addresses, transfers
from marts.weekly_activity
where asset_symbol = '${inputs.asset.value}'
    and days_in_week = 7
    and not is_pre_launch
order by activity_week
```

## Canadian coins since CADD's launch

<LineChart
    data={canadian_weekly}
    x=activity_week
    y=active_addresses
    series=asset_symbol
    title="Weekly active addresses"
/>

<LineChart
    data={canadian_weekly}
    x=activity_week
    y=transfers
    series=asset_symbol
    yFmt="#,##0"
    title="Weekly transfers"
/>

<DataTable data={canadian_coverage}>
    <Column id=asset_symbol title="Asset"/>
    <Column id=coverage_share title="Supply on chains we load" fmt="0%"/>
    <Column id=covered_chains title="Chains"/>
</DataTable>

These charts cover the share of each coin's supply shown above. The rest sits on chains we don't load transfers for.

## Any asset

<Dropdown data={asset_list} name=asset value=asset_symbol defaultValue="CADD" title="Asset"/>

{#if asset_coverage.length > 0}

Activity for {inputs.asset.value} covers <Value data={asset_coverage} column=coverage_share fmt="0%"/> of its supply today (<Value data={asset_coverage} column=covered_chains/>).

{:else}

DefiLlama doesn't list {inputs.asset.value}, so we can't say what share of its supply these charts cover.

{/if}

<LineChart
    data={asset_weekly}
    x=activity_week
    y=active_addresses
    yFmt="#,##0"
    title="Weekly active addresses"
/>

<LineChart
    data={asset_weekly}
    x=activity_week
    y=transfers
    yFmt="#,##0"
    title="Weekly transfers"
/>

Active addresses count wallets that sent or received a non-zero amount. Transfers count every transfer between wallets, including zero-value ones.
