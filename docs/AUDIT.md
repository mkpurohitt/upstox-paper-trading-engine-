# Product audit

**Scope:** every page, every tab and the main user flows of AlgoDesk, run the way a new user runs it (fresh checkout,
`.env` copied from `.env.example`, no API keys, mock market data), plus a review of the numbers the product shows.
Each defect below was reproduced, fixed at the root, and, where possible, pinned with an automated test.

## How it was tested

| Check | Result after fixes |
|---|---|
| Automated crawl: log in as the demo user and as an admin, open all 21 routes and click every tab (58 tab views); record page errors, console errors and warnings, failed API calls and visible error text | 0 issues |
| Scripted user flows (21): copilot questions, backtest from chat, open a strategy and run a backtest, save a new strategy, Code/DSL/Visual editors, optimiser, Live page, place a paper order, screener, options builder, pairs, technical, "Ask AI" hand-off, news summary, all portfolio tabs, profile save, data export, kill-switch dialog, command palette, theme | 21/21 pass, 0 console or API errors |
| Python tests (`pytest`) | 124 passed (4 new regression tests, 2 extended) |
| Copilot evals | 131/131, score 1.000 |
| Playwright e2e (desktop + mobile) | 27 passed, 1 skipped by design |
| `ruff`, `mypy` (CI scope), `eslint --max-warnings=0`, `tsc`, `vitest`, production `next build` | all clean (mypy had 12 errors carried over from earlier phases, now 0) |
| Market-data sanity: index vs constituents, cross-asset correlations, implied vs realised volatility, intraday autocorrelation | see "Accuracy" |
| Strategy-engine sanity: zero-cost backtests on a driftless market must not make or lose money systematically | passes (it did not before) |

## Why "most tabs were not working" on a fresh Windows install

The pages themselves rendered, but the backend they call was unreachable or misconfigured. On a fresh install every page
that loads data failed:

1. **`DATABASE_URL` pointed at PostgreSQL** in `.env.example`. Without Docker there is no Postgres, so the API could not
   start or answered every request with an error. **Fix:** local runs default to SQLite at `<repo>/var/algo.db`, resolved
   against the repository root whichever folder you start from. Production refuses SQLite.
2. **Blank values in `.env` became empty strings** (`VAULT_MASTER_KEY=`, `LLM_PRIMARY_API_KEY=`, `COOKIE_DOMAIN=` …):
   an empty encryption key broke broker connections and 2FA, and the copilot believed an LLM was configured. **Fix:**
   blank means "use the default".
3. **`localhost` can resolve to IPv6 (`::1`) on Windows** while the API listens on IPv4, so the web app's `/api` proxy
   failed. **Fix:** the proxy and WebSocket default to `127.0.0.1`.
4. **The run instructions used Unix shell syntax** (`VAR=value cmd`, `trap`, `&`). **Fix:** one cross-platform
   launcher, `uv run python scripts/dev.py`. It creates `.env` if missing, installs JS dependencies, seeds the database,
   starts the API and web app, waits until both answer, and stops both on Ctrl+C. It also detects busy ports.
5. **Unix-only code paths:** the Python sandbox (custom indicators, Code mode) imported the POSIX-only `resource`
   module and started its child without `SYSTEMROOT`; dedicated services used `add_signal_handler`. **Fix:** guarded
   for Windows. Some scripts also read or wrote files without an explicit UTF-8 encoding; fixed.
6. **No feedback when the backend is down.** **Fix:** a banner on every page (and the login page) says the API is
   unreachable, says how to start it, and reconnects by itself. Proxy errors now read "Can't reach the AlgoDesk API"
   instead of "Request failed (500)".

## Defects found and fixed

### Functional

| # | Where | Defect | Fix |
|---|---|---|---|
| F1 | Portfolio → Overlap | HTTP 500 as soon as any deployment was active (`Deployment.name` does not exist) | Joins the strategy name; regression test |
| F2 | Live → Paper desk, strategies | Every new order was rejected by the daily loss limit on an account holding an old, underwater position: "day P&L" counted the whole unrealised loss since purchase | Day P&L marks carried positions from the previous close (broker convention); regression test |
| F3 | All error toasts from the risk engine | The message was a raw Python dict (`{'message': ..., 'decision': {...}}`) | Readable message; the decision goes into `details`. Validation errors name the field |
| F4 | Risk audit trail | Passing checks carried failure text ("platform kill switch engaged", passed = true) | Detail recorded only for failed checks |
| F5 | Login / sign-up | Submitting before the page finished loading sent the form as a GET: **email and password in the URL** and browser history | Native submission disabled until hydrated; `method="post"` |
| F6 | Build → Code / DSL | Editor loaded from a CDN (and a different Monaco version) and failed offline or behind a firewall with an unhandled error | Monaco served locally; plain-text fallback editor; DSL tab is now an editable, schema-validated JSON editor with Apply/Revert |
| F7 | Live → Strategies | A deployment whose runner crashed vanished from the tab with no message | Errored deployments stay listed with the error and a **Restart** button (paper/notify; live requires redeploying with 2FA); new endpoint and test |
| F8 | Paper trading | Market orders filled on weekends and at night | Outside exchange hours paper orders queue as after-market orders and fill at the next open; the ticket says so up front |
| F9 | Option dashboards | React warning: Select switching from uncontrolled to controlled | Select is always controlled; "Loading…" placeholder for expiries |
| F10 | Shell | WebSocket "closed before the connection is established" warning on every load | A socket that is still connecting is closed after it opens |
| F11 | Arbitrage scanner | Footer printed a literal `~cost_bps`; a negative "best net annualised" was shown in profit green; annualisation used whole days | Interpolated text, sign-aware colour, fractional days to expiry |
| F12 | Screener | Field labels showed a cryptic " ·F" suffix | " (fundamental)" |
| F13 | Dev builds | The floating Next.js badge covered the sidebar's Collapse button | Disabled (errors still show the overlay) |
| F14 | First launch | Portfolio, Live and the copilot's portfolio answers were empty | The demo seed adds a paper portfolio and two deployments |
| F15 | Visual builder | React Flow attribution hidden without a Pro subscription (licence notice) | Attribution shown |

### Accuracy (numbers the product shows)

| # | Area | Problem | Fix |
|---|---|---|---|
| A1 | Backtester | Trailing stops were ratcheted with a bar's high and then tested against the same bar's low. That assumes the high came first, and it biased every trailing-stop backtest. Zero-cost EMA crossover on a driftless market: t-stat −5.6 (should be ≈ 0). Seeded result: −₹1.22 L, Sharpe −15.9 | No look-ahead; the t-stat is now +1.6 (noise). Same strategy: −₹13.5 K with ₹19 K of real costs, Sharpe −1.2. Two regression tests |
| A2 | Option pricing | Theta ran on calendar time while prices only move during sessions, and implied vol sat below realised. Short straddles lost every day in backtests (−₹90 K in 6 weeks, Sharpe −14.6) | Business-time variance with an overnight gap share, quoted as calendar IV (NSE convention). Variance risk premium of ~10% over realised. The decay chart and the options builder's "days forward" now hold over weekends and bleed during sessions |
| A3 | Mock indices | NIFTY, SENSEX, Bank Nifty and sector indices were simulated independently of their stocks: NIFTY +7.3% over a year vs constituents −0.3%, and sector indices moving against the heatmap | Indices are cap-weighted composites of their constituents; stocks load on market + sector factors. Average pairwise correlation 0.24, NIFTY vol ≈ 13% |
| A4 | Mock live prices | Prices kept moving after the close while the header said "Market closed" | Prices stand at the last close when the exchange is closed |
| A5 | Portfolio → Performance | Equity curve and "winning days" used realised P&L only (every purchase day counted as a loss; price moves ignored) | Marked to market daily, today at live prices; adds max drawdown; best/worst day dated |
| A6 | Options builder | Margin estimate ignored hedges (₹1.43 L for a NIFTY iron condor) | Defined-risk structures charged at max loss plus exposure (₹40.7 K for the same condor); naked shorts by index/stock rate |

Results checked and found correct (no change needed): option chain (ATM straddle ≈ 0.8·S·σ·√T, ±1σ expected range,
max pain, PCR), NSE expiry calendar including holiday shifts (24 Nov 2026 Guru Nanak Jayanti → 23 Nov), NIFTY lot 65,
put-call parity, payoff breakevens and max loss, cost model totals, intraday return autocorrelation ≈ 0.

## Second scan (30 Nov 2026): bugs found and fixed, plus thesis agents

The whole app was scanned again after the Charts terminal landed: API fuzzing of all 197 operations (489 calls, no unexpected
5xx), a quote-vs-candle consistency sweep, the crawl of every route and tab, scripted flows, the charts suite, and code review of
the simulator, search and live runner.

| # | Where | Defect | Fix |
|---|---|---|---|
| S1 | Quotes vs charts | The live quote, the last 1-minute bar, the 5-minute/hourly bars and today's daily bar showed different last prices (forming minute missing, random tick noise, candles rounded to paise while quotes used the 0.05 tick) | Forming minute included and closed at the live price, noise removed, one tick rule for both; 400-case sweep across asset classes and times of day: 0 mismatches; regression test |
| S2 | Options / futures quotes | Previous close was priced "now minus 24 hours" (so day change on options was wrong all day) and after the close the price kept decaying overnight and over weekends | Previous close struck at the prior session close; closed-session quotes stay at the closing print; forming bars priced at their end time |
| S3 | MCX | Commodities ran on NSE hours (09:15–15:30) in the simulator; evening bars never formed. The live bar builder bucketed MCX strategies from 09:15 and closed daily bars at 15:30 | Per-exchange sessions (MCX 09:00–23:30) in the simulator and the live `BarBuilder`; the last bucket is cut at the session close; tests |
| S4 | BSE prices | BSE candles were off the 0.05 tick after the BSE premium was applied | Snapped to the tick after the premium (quotes and candles) |
| S5 | Instrument search | "NIFTY FUT", "NIFTY 26000 CE" and "reliance call" found nothing; futures were sorted alphabetically (JAN before DEC) | Multi-word matching on symbol, name and kind words; derivatives by nearest expiry then strike; test |
| S6 | Production build | Built without `NEXT_PUBLIC_WS_URL`, the site's own Content-Security-Policy blocked its WebSocket (the browser connects to `<host>:8000`, the policy allowed only `127.0.0.1:8000`): live prices, order and deployment updates silently stopped | The policy allows the client's fallback origin when the variable is unset, and exactly the configured origin when it is set; verified on a production build |
| S7 | Charts | With several indicators, the legend grew over the chart and swallowed clicks: a rectangle or horizontal line drawn in the top-left area was never created | Legend rows let clicks through while a drawing tool is active |
| S8 | News | Two tabs on the page were both labelled "Economy" (feed filter and calendar) | Calendar tab renamed "Macro" |
| S9 | Packaging | The unanchored `build/` rule in `.gitignore` matched `apps/web/src/app/(app)/build/`, so the **Build page was never committed**: it worked in the development workspace but every archive or clone answered `/build` with a 404. Found by installing and running the app from the zip in an empty folder | Build-output ignore rules anchored to the repo root and package folders; the page sources are tracked; the from-zip run is now part of verification |

**Thesis agents and desks** were added in the same round (see README and DECISIONS #97–105) and verified with 14 unit tests,
4 API tests (pipeline, invalidation/loss budget/term, desks, isolation, revise), an e2e test on desktop and mobile, and a scripted
UI flow on the production build (create → research → validation → launch → review → journal → desk).

| Check (fresh `scripts/dev.py --reset`, production `next build` + `next start`) | Result |
|---|---|
| Python tests (`pytest`, all packages) | 157 passed |
| `ruff check`, `mypy` (CI scope) | clean |
| Alembic upgrade → downgrade base → upgrade, `alembic check` | clean, no drift |
| Copilot evals | 131/131, score 1.000 |
| `eslint --max-warnings=0`, `tsc`, `vitest` (69), production `next build` | clean |
| Crawl of 27 routes (incl. agents and desks) and every tab, demo + admin, on the production bundle | 0 issues |
| Scripted flows (21) and the charts suite (30 checks) | all pass |
| Playwright e2e, desktop + mobile | 31 passed, 1 skipped by design |
| API fuzz (489 calls over 197 operations) | no unexpected 5xx |
| Server log over the whole run | no exceptions; agent reviews run on schedule |
| `algo-platform.zip` unpacked into an empty folder: `uv sync --frozen`, `pnpm install --frozen-lockfile`, `scripts/dev.py --reset`, then pytest, the crawl, the scripted flows and the agents flow | stack up in ~22 s; 157 passed; 0 issues |

## Third pass (1 Dec 2026): connect any Indian broker and trade from the app

Scope: let users connect their own broker account and place, modify and cancel orders and read their books, for every Indian broker
with public API documentation, plus an external order API for TradingView / Python.

What was built and how it was checked:

* **41 broker adapters** (catalogue in ARCHITECTURE.md) behind the existing `BrokerAdapter` interface, each with its documented login
  flow. Verified with recorded-shape fake transports: login/checksum maths (Kite, Fyers, Upstox, Noren GenAcsTok, Flattrade, Groww,
  Motilal, IIFL Capital, Rupeezy, Arrow, Paytm, HDFC Sky, Pocketful), order placement for every adapter, modify/cancel, books, and
  unit conversions (MCX lots for Kite/Vortex, Motilal lots, paise for Sahi/Nubra).
* **Instrument masters** for every broker that needs tokens; parsers tested on sample files for Noren (zip), XTS (pipe, both
  layouts), Kite, Upstox, Angel, Dhan, Fyers (headerless), 5paisa, Groww, Definedge, plus garbage-tolerance tests.
* **Bugs found while building it and fixed**: unauthenticated requests were sent when a session was missing (126 of 164 probed calls
  across adapters reached the network) - now refused before any request for all 41 adapters; a paper API key could have cancelled a
  live order by ID - orders are scoped to the key's mode; a live key whose broker was disconnected would have fallen back to another
  broker - it is now revoked; the IP allow-list could be bypassed by sending `X-Forwarded-For` - only a private-network proxy's last
  hop is believed; manual live orders were limited to one per 30 s by single-use TOTP codes - replaced with a 15-minute unlock;
  the catalogue test still expected 10 brokers.
* Tests: 268 Python tests (broker gateway 128, API including the external API, key management, approval queue, live unlock and
  broker tools), Playwright flows for the connect wizard, API key → webhook → approval → position, and the Trade page on desktop and
  mobile. `make typecheck` now covers the whole broker gateway.

* **Live path, end to end, over real HTTP**: a local stand-in speaking the Symphony XTS protocol (session, profile, balance,
  orders, modify, cancel, books, holdings, instrument master) was connected through the UI as "Other XTS broker". Verified:
  wizard → one-click login → master download (cached for the day) → symbol lookup → health check → live ticket order after a
  15-minute 2FA unlock → positions and the broker's books → live API key → option order (token 40001, lot 65) → limit →
  modify → cancel → close all → funds, with zero unauthenticated broker calls. This found and fixed four more problems: live order
  status never left "pending" (the reconciliation routine existed but nothing ran it), broker instrument lookup only matched one
  substring ("NIFTY 26000 CE" found nothing), positions from brokers without an LTP showed a loss equal to the whole position, and
  `ping` named no account.
* **Production build** (`next build` + `next start`): Playwright 37/37 (desktop + mobile; one mobile-only test skipped on desktop),
  route crawl 0 issues for user and admin, external-API fuzz of 1,511 malformed/hostile requests with 0 server errors. The fuzz also
  showed that the per-IP limiter would throttle webhook senders that share IPs (fixed: per-key limit, DECISIONS #119). `make evals`
  was silently a no-op because a folder has the same name (fixed with `.PHONY`); evals score 1.000 on 131 cases.

Not verifiable from this sandbox: real broker endpoints are not reachable here, so no live login or order was sent to any broker.
Field names come from each broker's published docs; the first live use of each broker should be a small test order (see below).

## What still needs a human before going live

These are not code defects. They are decisions and credentials only the operator can provide (see COMPLIANCE.md §9):
broker API keys and the static egress IP, exchange Algo-IDs, Razorpay live keys, an LLM API key, SEBI IA/RA status for
advice, legal pages (terms, privacy, grievance officer), and production secrets (`JWT_SECRET`, `VAULT_MASTER_KEY`).
Docker images were validated, but no Docker daemon was available to build them in the audit environment.

For broker connectivity specifically: for each broker you enable, register the redirect URL and static IP with that broker, log in
once, run *Test connection*, check the instrument master loaded, then place and cancel one small limit order far from the market
and confirm it in the broker's own app. Kotak Neo and ICICI Breeze map symbols by formula rather than a downloaded master; check one
option and one future order for those two brokers before relying on them.
