# NSE research agent

Private personal NSE research and alert agent. **Alert-only.** This repository never places orders, never stores order credentials, and never talks to a broker order API.

Step 1 is the data foundation. Step 2 is the universe funnel. Step 3 is strategies and the paper ledger. Step 4 is the host live monitor. Step 5 is the private phone API, pairing, and deduped primary alerts:

- Official Upstox NSE instrument master ingest
- Dated NSE cash snapshot (`EQ` series only)
- Daily history download with rate-limit spacing
- Gap marks (missing bars are recorded, never invented)
- Freshness metadata (`source`, `as_of`, interval, delayed REST label)
- Versioned broken and illiquid filters (`BROKEN@1.0.0`, `LIQUIDITY@1.0.0`)
- Cheap screen of survivors (`SCREEN@1.0.0`)
- Dated funnel counts, drop reasons, and a point-in-time file
- Daily S1 trend continuation and S2 prior-day high break (`S1@1.0.0`, `S2@1.0.0`)
- Silent C2 RSI challenger (`C2@1.0.0`) and B0 naive hold baseline (`B0@1.0.0`)
- Paper fills, costs, outcome labels, and a ledger of every evaluation including NO TRADE
- Replay of a stored session with a diff against the recomputed log
- Local SQLite store
- FastAPI health, status, funnel, ledger, paper, feed, and scorecard on localhost
- WebSocket monitor on the passer set plus open paper ideas, LTPC mode (`FEED@1.0.0`)
- Closed 1m / 5m / 15m / daily candle build in IST. Forming bars are not strategy inputs
- Stale-feed mute, reconnect, and incomplete-session marks
- After-close evaluation of S1 and S2 on closed daily bars
- Daily scorecard
- Private paired API for Home funnel, signals, history, paper, daily report, and settings / health
- Phone pairing with a one-time host code and a hashed device secret
- Deduped primary S1/S2 paper alerts. Challengers, NO TRADE, duplicates, and stale feeds stay off the lock screen
- FCM only when host credentials and a paired device token exist. Otherwise a local notification log

There is no permanent 50-name watchlist. Survivors can be a large set. Challengers stay silent. Step 6 is the private Android dashboard in `android/`. Step 7 is hardening: replay honesty, a stale-feed drill, ledger export, and frozen versions.

This is research infrastructure, not investment advice.

Step 6 adds a private Kotlin / Jetpack Compose APK: pairing, Home funnel, signals, signal detail, history including losers, paper performance, daily report, and settings / health. The phone caches the last good read. If the host is down it shows **agent unreachable**. Stale feeds grey the cards. Empty funnel, empty signals, and empty history have their own states. There are no order buttons.

Step 7 does not start the 20-day paper clock. See [docs/app-ready-checklist.md](docs/app-ready-checklist.md) and [VERSIONS.md](VERSIONS.md).

## What you need

- Windows laptop as the market-hours host (Mac is backup)
- Python 3.11 or newer
- An Upstox account and a **read-only Analytics Token** (or another market-data access token)
- Token stored on the host, **outside this repository**

Do not paste the token into chat, issues, commits, or screenshots.

## Windows setup

Open PowerShell in the repo folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

If `py -3.12` is missing, install Python 3.12 from python.org and tick **Add python.exe to PATH**.

### Prove the offline path (no token)

```powershell
pytest
python -m nse_research_agent offline-bootstrap
python -m nse_research_agent run-pipeline --as-of 2026-12-15
python -m nse_research_agent run-session --as-of 2026-12-15
python -m nse_research_agent record-window --from 2026-11-25 --through 2026-12-15
python -m nse_research_agent replay-session --from 2026-11-25 --through 2026-12-15
python -m nse_research_agent export-ledger
python -m nse_research_agent stale-feed-drill --as-of 2026-11-25
python -m nse_research_agent versions
python -m nse_research_agent monitor --offline --as-of 2026-12-15
python -m nse_research_agent after-close --offline --as-of 2026-12-15
python -m nse_research_agent scorecard
python -m nse_research_agent dispatch-alerts --as-of 2026-11-25
python -m nse_research_agent pair-start
python -m nse_research_agent status
python -m nse_research_agent serve
```

Then open `http://127.0.0.1:8000/health`. Host-local operator reads stay on localhost: `/status`, `/universe/pipeline/latest`, `/ledger/latest`, `/paper/latest`, `/feed/latest`, `/scorecard/latest`. The phone uses the paired `/v1` routes after exchanging the pairing code.

Offline commands use committed fixtures or a simulated LTPC tape. They do not call Upstox. `offline-bootstrap` loads the fixture cash list, fixture daily history, then dry-runs the funnel as of 2026-12-15. `run-session` evaluates passers. `record-window` stores evaluations for each session in a window. `replay-session` recomputes stored candles and diffs the stored log, card prices, and alerts. It does not rewrite the ledger. Missing stored sessions are a failure. `export-ledger` writes JSON and CSV, including losers and expiries. `stale-feed-drill` runs a simulated silent name past the stale rule and checks that live-looking alerts stay muted. `monitor --offline` replays simulated ticks for the passer set and builds closed candles. `after-close` marks the session complete or incomplete, writes the daily scorecard, and dispatches primary alerts when the feed is healthy. `dispatch-alerts` can also write the local notification log for a stored session.

Starting filter defaults, frozen as version `1.0.0`:

- Broken: missing or duplicate key, no history, last bar older than the as-of session, fewer than 51 closed bars, impossible OHLC, untrusted corporate action, or a feed gap in the 51-session lookback
- Illiquid: last close below ₹20, median turnover of the last 20 sessions below ₹1 crore, fewer than 18 of the last 20 sessions with volume, or any zero-volume day in the last 5 sessions
- Screen pass if the name could still fire a v1 rule: S1-shaped (close above a non-falling 50-day average), S2-shaped (close above yesterday's high or within 1% of it), C2-shaped (RSI(14) below 30, logging enabled), or an open paper idea

The screen is looser than the full S1/S2 rules. Full strategy math runs only on passers.

Starting strategy defaults, frozen as version `1.0.0`:

- S1: 50-day average rising and close above it; pullback in the last 5 sessions that tags the 20-day without a close below the 50-day; close back above the 20-day; volume at least the 20-day average. Stop is the wider of the pullback low and 1.5×ATR, max risk 4%. Target 2R. Horizon 10 sessions.
- S2: close above the 50-day; close above yesterday's high; volume at least 1.5× the 20-day average; range not more than 2.5×ATR. Stop below the breakout day's low. Skip the fill if the next open is more than 0.5×ATR above the breakout close. Horizon 5 sessions.
- C2 (silent): prior RSI(14) below 30, RSI turns up, regime not a close below a falling 50-day. Target 1.5R. Horizon 5. Logged, never a phone alert.
- B0: for each primary BUY, a naive same-horizon hold after the same costs.
- Paper: decision on the closed bar; entry next session open plus 0.05% slippage; 0.20% illustrative round-trip cost; same-bar stop and target assume the stop first; gap through the stop fills at the open.
- Outcome labels: `HIT_T1`, `HIT_SL`, `INVALIDATED`, `EXPIRED`, `UNSCORED_DATA`.
- Daily primary cap is 5. Overflow stays on the Signals list and is not pushed.
- Phone push is primary S1/S2 BUY paper ideas only. A second dispatch of the same card is a duplicate and is suppressed.
- A stale or incomplete feed mutes alerts. Challengers stay silent.

### Token ritual for live data

1. Sign in to the Upstox developer console.
2. Create or open a **data-only** app. Do not enable order APIs for this agent.
3. Generate an Analytics Token (read-only, about one year). Prefer this over a daily trading access token.
4. Store the token on the Windows host in one of these ways.

Environment variable for the current PowerShell session:

```powershell
$env:UPSTOX_ACCESS_TOKEN = Read-Host "Paste the market-data token"
```

Or a file outside the repo:

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\nse-research-secrets" | Out-Null
notepad "$env:USERPROFILE\nse-research-secrets\upstox-token.txt"
$env:UPSTOX_TOKEN_FILE = "$env:USERPROFILE\nse-research-secrets\upstox-token.txt"
```

Put only the token in that file. The agent refuses a token file that lives inside this repository.

Confirm the host can see that a token is set, without printing it:

```powershell
python -m nse_research_agent status
```

`token_configured` should be `true`. The token value is never printed.

### Live data commands

These fail clearly unless `UPSTOX_ACCESS_TOKEN` or `UPSTOX_TOKEN_FILE` is set:

```powershell
python -m nse_research_agent ingest-instruments --live
python -m nse_research_agent download-history --live
python -m nse_research_agent monitor --live
python -m nse_research_agent after-close --live --as-of 2026-12-15
```

The live monitor authorizes one Upstox Market Data Feed V3 socket, subscribes the passer set in LTPC, reconnects with a fresh authorize URL, and rebuilds closed IST candles. It does not subscribe the full cash list. REST history stays labeled `delayed_rest`. A stale symbol or a down socket mutes live-looking alerts. Host sleep, a dead socket, or a silent subscribed name marks the session incomplete. Incomplete sessions are operations failures and are not scored as strategy skill.

Instrument ingest downloads the official Upstox beginning-of-day file:

`https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz`

The cash snapshot keeps NSE `EQ` names only. Indices, F&O, other exchanges, and other series are dropped and counted.

History uses Upstox Historical Candle V3, daily bars, with spacing that stays inside the documented standard limits (50/s, 500/min, 2000/30 min). REST history is labeled `delayed_rest`. It is never labeled live.

A wide cash list can take more than one evening. Re-run `download-history --live` until freshness shows the survivor set complete. Do not clip the universe back to a 50-name watchlist to make a download finish.

## Local data

Default paths:

- SQLite: `data/nse_research.db`
- Downloaded instrument archive: `data/instruments/NSE.json.gz`
- Point-in-time funnel files: `data/universe/pipeline-YYYY-MM-DD-<id>.json`

Override with `NSE_AGENT_DATA_DIR` or `NSE_AGENT_DB`. `data/` is gitignored.

Every stored bar carries `source`, `as_of`, and interval. Gaps are written to `candle_gaps`. Missing sessions follow the written NSE cash calendar in the package for 2025 and 2026.

## Pairing and phone API

On the host:

```powershell
python -m nse_research_agent pair-start
python -m nse_research_agent serve
```

`pair-start` prints a one-time code. The phone posts that code to `POST /pair` and stores the returned device secret. Later phone calls send `Authorization: Bearer <device_secret>`. Pairing codes and device secrets are never written to status JSON.

Phone routes, all paired:

- `GET /v1/home` funnel counts, feed status, paper snapshot
- `GET /v1/signals` and `GET /v1/signals/{evaluation_id}`
- `GET /v1/history`
- `GET /v1/paper`
- `GET /v1/report/daily`
- `GET /v1/settings`
- `GET /v1/notifications`

`GET /health` stays a minimal reachability payload: status, pairing required, orders disabled.

Without FCM credentials the host writes `data/notifications/notifications-YYYY-MM-DD.jsonl`. Optional FCM uses a service-account JSON **outside this repository**:

```powershell
$env:FCM_SERVICE_ACCOUNT_FILE = "$env:USERPROFILE\nse-research-secrets\fcm-service-account.json"
$env:FCM_PROJECT_ID = "your-firebase-project-id"
```

Do not paste FCM JSON, pairing codes, or device secrets into chat, issues, commits, or screenshots.

## FastAPI

```powershell
python -m nse_research_agent serve
```

Binds to `127.0.0.1:8000` by default. Set `NSE_AGENT_HOST` only to localhost or a private LAN address. Public binds are refused. Host-local operator endpoints:

- `GET /health`
- `GET /status`
- `GET /universe/latest`
- `GET /history/freshness`
- `GET /universe/pipeline/latest`
- `GET /ledger/latest`
- `GET /paper/latest`
- `GET /feed/latest`
- `GET /scorecard/latest`
- `POST /pair`
- `GET /pair/status`

There is no order endpoint.

## Android app

The phone app lives in `android/`. It talks only to the paired `/v1` API. It does not host the WebSocket, does not run strategies, and does not place orders.

Build a debug APK (Android SDK 35, JDK 17+):

```bash
cd android
./gradlew :app:assembleDebug :app:testDebugUnitTest
```

The APK is `android/app/build/outputs/apk/debug/app-debug.apk`.

Install it on the phone (sideload; this is not a Play Store app):

1. On the Windows host, bind the API to a private LAN address and start pairing:

```powershell
$env:NSE_AGENT_HOST = "192.168.1.20"   # replace with the laptop LAN IP
python -m nse_research_agent pair-start
python -m nse_research_agent serve
```

2. Keep the phone on the same LAN or personal mesh VPN. Public binds stay refused.
3. Allow install from this source, then install the debug APK.
4. Enter `http://<laptop-lan-ip>:8000` and the one-time pairing code.
5. Do not paste the pairing code, device secret, Upstox token, or FCM JSON into chat or the repo.

The default host bind remains `127.0.0.1`. A physical phone cannot reach localhost on the laptop. Use the LAN IP.

Push: without FCM the host writes a local notification log. After pairing, the app can raise a local notification from `GET /v1/notifications` when it refreshes. FCM on the phone needs your own `google-services.json`, which stays out of this repository.

## Safety rules

- No order placement, modify, cancel, GTT, or square-off
- No scraping and no unofficial quote fallback
- No token values in logs, status JSON, or error text
- No pairing secrets or FCM credential values in logs, status JSON, or error text
- Private bind only. Pair the phone. Do not put the engine on the public internet
- Private use only. Do not redistribute broker quotes
- Android shows no order buttons and stores no order credentials
- Replay diffs the stored ledger. It does not invent a new one
- Export is the operator record. Do not ask a model what the ledger contains
- The 20-day paper clock stays off until the app-ready checklist is true

## Tests

```powershell
pytest
```

Tests use fixtures and do not need a live Upstox token.
