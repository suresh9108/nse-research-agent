# App-ready checklist result

**Date:** 16 Dec 2026 (Asia/Calcutta)  
**Build:** Step 7 hardening  
**Paper clock:** not started  
**Live Upstox:** not tested on this pass. No market-data token was used.

This is the written result of the wide-scan spec section 11 checklist. Building v1 is not Day 1. The 20-day paper clock stays off until every box is true.

**Overall: not app-ready. Do not start paper Day 1.**

## Hardening done on this pass

| Check | Result | Evidence |
| --- | --- | --- |
| Replay honesty | Pass on fixtures | `replay-session` recomputes stored candles and diffs the stored log, card prices, and alerts. It does not rewrite the ledger. Fixture window 2026-11-25 through 2026-12-15: 1971 stored / 1971 replay, empty diff. CIPLA S1 `HIT_SL` and SBILIFE S1 `EXPIRED` stayed visible. |
| Stale-feed drill | Pass on simulated tape | `stale-feed-drill --as-of 2026-11-25` marked ADANIENT stale, muted dispatch, sent 0 alerts, left the paper ledger unchanged. `live_upstox_tested: false`. |
| Ledger export | Pass | `export-ledger` wrote JSON and CSV, including `HIT_SL` and `EXPIRED`. Export scan found no pairing secrets or tokens. |
| Version freeze | Pass | `VERSIONS.md` and `versions`. C1 deferred in writing. C2 silent. `COST@1.0.0` frozen as the illustrative research band. |
| No orders | Pass | No order path, no order credentials. |

## Section 11

### Data

| Item | Result | Notes |
| --- | --- | --- |
| Confirmed vendor login for market data only | Blocked | Token ritual is written. Live login was not run. |
| Instrument master | Partial | Offline fixture ingest works. Live Upstox master was not downloaded. |
| Dated full cash snapshot | Partial | Fixture cash list is 48 names. Live full NSE `EQ` snapshot was not taken. |
| Daily history for survivors with gaps marked | Partial | Fixture history and gap marks work. Live survivor history was not downloaded. |
| WebSocket reconnect on the passer set | Partial | Simulated reconnect is tested. Live Upstox socket was not opened. |
| IST closed bars | Pass | Forming bars are not stored and are not strategy inputs. |
| REST never labeled live | Pass | REST history stays `delayed_rest`. Replay flags a card labeled live against a non-live bar. |

### Universe

| Item | Result | Notes |
| --- | --- | --- |
| Broken and illiquid drops logged | Pass on fixtures | Reasons stored. Fixture funnel: cash 48, broken 2, illiquid 4, survivors 42. |
| Screen versioned | Pass | `SCREEN@1.0.0` |
| Full strategies only on passers | Pass | S1/S2/C2 run on passers. |
| Home shows funnel counts | Pass in code | Step 6 API and APK. This pass rebuilt the APK and did not install it on a phone. |
| No silent 50-name clip | Pass in design | No permanent 50-name cap. Live wide list still unproven. |

### Signals

| Item | Result | Notes |
| --- | --- | --- |
| S1 and S2 versioned | Pass | `S1@1.0.0`, `S2@1.0.0` |
| C1/C2 silent or deferred in writing | Pass | C2 silent logger. C1 deferred in `VERSIONS.md`. |
| Full payload | Pass | Alert cards require the written payload fields. |
| Closed bars | Pass | Daily rules use closed bars. |

### Paper

| Item | Result | Notes |
| --- | --- | --- |
| Ledger rules in section 6 | Pass on fixtures | Next-open fill, stop-first, costs, labels. |
| Losers and expiries visible | Pass | History, replay, and export keep `HIT_SL` and `EXPIRED`. |
| Versions frozen | Pass with note | Frozen at 1.0.0. Cost remains illustrative until a tariff sheet is frozen. |

### Alerts and safety

| Item | Result | Notes |
| --- | --- | --- |
| Screens in section 7 | Partial | 0.7.0 debug APK rebuilt and Android unit tests passed on this VM. No emulator or phone install in this pass. |
| Dedupe | Pass | Second dispatch of the same card is suppressed. |
| Stale mute | Pass on simulated drill | Live stale mute was not tested. |
| No order UI | Pass | Source scan and API tests. |
| Unreachable state | Pass in code | Phone cache plus agent unreachable. Not retested on a device in this pass. |

### Operations

| Item | Result | Notes |
| --- | --- | --- |
| Host named and sleep policy known | Partial | Windows is the named market-hours host. Sleep policy on that laptop was not verified here. |
| Token ritual written | Pass | README. Token stays outside the repo. |
| Ledger exportable without asking a model | Pass | `export-ledger` |

## Remaining blockers before paper Day 1

1. Put a read-only Upstox market-data token on the Windows host. Do not paste it into chat.
2. Run live instrument ingest, live daily history for survivors, and a live passer-set WebSocket session. This pass did not do that.
3. Confirm the live cash snapshot is the full NSE `EQ` list for that day, not the 48-name fixture.
4. Verify Windows sleep is disabled for 09:00–15:45 IST, or accept incomplete sessions as unscored.
5. Sideload the rebuilt APK on the phone, pair on the LAN or mesh VPN, and confirm unreachable, stale, and no-order screens on the device. This pass rebuilt the APK and ran unit tests only.
6. Optional: configure FCM with credentials outside the repo. Local notification log works without FCM.
7. Keep `COST@1.0.0` until a tariff-sheet number is written. A later cost change needs a new version id and is not Day 1 work unless you choose it before the clock starts.

Do not start the 20-day paper clock from this checklist.
