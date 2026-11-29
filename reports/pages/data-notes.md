---
title: Data notes
sidebar_position: 4
---

Things we found in the data and how each one is handled.

```sql qcad_off_ethereum
select sum(supply_native) as supply_native
from marts.daily_chain_supply
where asset_symbol = 'QCAD'
    and chain != 'Ethereum'
    and supply_date = (select max(supply_date) from marts.daily_chain_supply)
```

## BRZ's legacy 150M

Adding up mints and burns across both BRZ contracts gave about 158M on Ethereum, while Etherscan showed about 8.2M for the 2023 contract. The gap was exactly 150M, all on the 2019 contract, where 93.4% sits in two wallets and 2% is stuck in the token contract itself. It's left out of supply ([#16](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/16)), but transfers on that contract still count as activity.

DefiLlama doesn't list BRZ, so its supply is Ethereum only.

## A7A5's supply mechanics

Adding up mints and burns overstated A7A5's supply by about 411M. Nearly all of that, 410.6M, was tokens sent into a wrapper contract, which leaves supply without a standard burn. Supply also seems to appear without mint events: rebuilding balances from transfers leaves 2,787 wallets below zero, which is consistent with yield being credited directly to holders.

Because supply moves both ways outside standard events, A7A5's supply comes from DefiLlama instead ([#17](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/17)). Its activity figures are still valid. A7A5 mainly circulates on Tron, so Ethereum is a partial view of its use.

## QCAD off Ethereum

QCAD has <Value data={qcad_off_ethereum} column=supply_native fmt="#,##0"/> outside Ethereum, which is why its all-chains figure sits slightly above its Ethereum figure. QCAD issued before its prospectus is a separate contract, tracked as `QCAD_LEGACY` and left out of these charts.

## The stale RUB rate

The Bank of Canada stopped publishing the rouble rate after 2026-04-30. The last rate is carried forward and flagged as stale from 2026-05-08, so A7A5's CAD value from then on uses an old rate.

## Jumps when a data source changes

Headline supply uses DefiLlama's all-chains figure when one exists, and our Ethereum figure before that. The first all-chains day can look like sudden growth, so these charts start each coin at that day. QCAD is the exception, because its switch moved supply by only 0.1%.

DefiLlama doesn't track XSGD on Base, so that chain comes from our own Base mints and burns instead, from its first mint on 2025-09-18, and is added to DefiLlama's other chains. It isn't a change of source: Base supply builds up from zero, so it creates no jump.

| Asset | First all-chains day | Change on that day |
|---|---|---|
| CADD | 2026-05-04 | +96.2% |
| XSGD | 2025-07-16 | +76.8% |
| CADC | 2023-12-08 | +21.4% |
| EURC | 2022-06-30 | -44.6% |
| QCAD | 2026-07-11 | +0.1% |

CADD's change falls on its launch day, so it can't be read as the effect of launching.

## How activity is counted

- **Zero-value transfers:** these don't count toward active addresses, senders or receivers. Anyone can send one to any wallet, so they look like spam rather than usage, and 11.4% of EURC's addresses appear in nothing else. Spam using tiny non-zero amounts isn't caught.
- **Before launch:** CADD's activity before its 2026-05-04 launch is flagged and left out of adoption figures.
- **Ethereum, Base and Avalanche:** transfers are loaded for Ethereum, for CADD, CADC, XSGD and AUDD on Base ([#10](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/10)), and for JPYC, EURC and XSGD on Avalanche ([#35](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/35)). EURC on Base isn't loaded yet, and usage on other chains isn't counted, even where supply is. A wallet active on more than one chain counts once. Activity ends at the latest complete UTC day every chain has reached, so the day still being loaded is left out until the next run.

## Avalanche, and why not Polygon or Arbitrum

Transfers on other chains come from Google's public blockchain datasets in BigQuery, which bill by the days scanned, not by the contracts read: filtering on a contract address doesn't reduce the cost ([#35](https://github.com/SeanC66/Non-USD-Stablecoin-Analysis/issues/35)). Against the 1 TiB monthly free tier, dry runs in November 2026 gave:

| Chain | One day | Daily load per month | Full history |
|---|---:|---:|---:|
| Avalanche | 0.93 GB | 28–56 GB | 1,538 GB |
| Arbitrum | 5.36 GB | 161–320 GB | 4,887 GB |
| Polygon | 27.4 GB | 823–1,650 GB | 30,687 GB |

- **Avalanche** (JPYC, EURC, XSGD) is loaded. History from 2026-01-01 arrives in December 2026, and from JPYC's 2025-10-27 launch in January 2027. Older Avalanche history for EURC and XSGD isn't loaded (about 859 GB, and not needed for the launch comparison), so cross-chain activity figures for those two step up where Avalanche coverage starts, and Avalanche is left out of the never-negative supply check.
- **Polygon** is dropped: its daily load alone would use most or all of the free tier.
- **Arbitrum** is dropped: its backfill would take more than five months of free tier for about 37,000 tokens (CADC and XSGD).

Supply on all three chains is still counted through DefiLlama's all-chains figure. Polygon and Arbitrum transfers could be loaded at no BigQuery cost through a public RPC's `eth_getLogs`, filtered by contract, which is a possible follow-up.
