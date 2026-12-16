# Frozen v1 versions

These numbers are frozen for the first paper window. Change a number only with a new version id, between evaluation windows. The 20-day paper clock is **not** started by this freeze.

This is research infrastructure, not investment advice. Paper alerts are not a recommendation to buy or sell. The app will not place an order.

## Frozen ids

| Area | Version | Status |
| --- | --- | --- |
| Broken filter | `BROKEN@1.0.0` | Frozen |
| Liquidity filter | `LIQUIDITY@1.0.0` | Frozen |
| Screen | `SCREEN@1.0.0` | Frozen |
| S1 daily trend continuation | `S1@1.0.0` | Frozen primary |
| S2 prior-day high break | `S2@1.0.0` | Frozen primary |
| C2 RSI mean reversion | `C2@1.0.0` | Silent logger. Never a phone alert |
| B0 naive hold | `B0@1.0.0` | Baseline record beside each primary BUY |
| Feed | `FEED@1.0.0` | LTPC, 30s stale rule, one connection |
| Costs | `COST@1.0.0` | Frozen research band: 0.05% slippage, 0.20% illustrative round trip |

`COST@1.0.0` stays labeled `illustrative_until_tariff_sheet`. It is the frozen paper default until a tariff-sheet number is written and given a new version id.

## C1 deferred in writing

`C1` intraday VWAP reclaim is **deferred** for v1.

- It is not implemented as a silent logger.
- It is not a phone alert source.
- Track B and 15-minute S2 stay off.
- Enable C1 only after daily data quality is proven, and only with a written version id.

Print the freeze:

```powershell
python -m nse_research_agent versions
```

The phone Settings screen shows these versions read-only, including `C1 deferred`.
