# AlgoDesk

**AI-first research and algorithmic trading platform for Indian markets**: NSE, BSE and MCX, across cash, futures and options.
Research with an AI copilot and 12 analysis dashboards, build strategies visually or as JSON, backtest them with Indian costs, paper-trade
on live prices, and deploy to ten brokers behind a pre-trade risk engine. Everything runs offline with deterministic mock data, so the
whole product works without any API keys.

![Copilot answering with a backtest card](docs/screenshots/copilot-backtest.png)

![Charts terminal](docs/screenshots/charts-terminal.png)

| | |
|---|---|
| ![Option chain](docs/screenshots/option-chain.png) | ![Visual strategy builder](docs/screenshots/strategy-builder.png) |
| ![Options strategy builder](docs/screenshots/options-builder.png) | ![Portfolio](docs/screenshots/portfolio.png) |

## Features

**Copilot (home)** — streaming answers with live tools: quotes, charts and technicals, option chains (PCR, max pain, OI buildup),
payoffs and Greeks, fundamentals, news, all NSE MCP tools (FII/DII flows, corporate actions, results calendar, bulk/block deals,
shareholding), screeners and scanners, your portfolio, and strategy drafting (DSL JSON) → backtest → deploy. A deployment always
needs your confirmation in the UI. Answers include rich cards, cited knowledge-base sources, follow-up chips, and history with pin,
rename, search and share. Every dashboard has an **Ask AI about this** button that hands its context to the copilot.

**Build** — visual node editor, form editor, Monaco JSON editor with schema validation and code mode, all compiling to one
versioned [strategy DSL](docs/STRATEGY_DSL.md). Templates: EMA crossover, short straddle with SL, Bank Nifty iron condor, pair trade,
RSI mean reversion, Supertrend + ADX, opening range breakout.

**Backtesting** — event-driven and vectorised engines, intraday square-off, options legs priced with Black-Scholes, effective-dated
Indian charges (STT, exchange, SEBI, stamp duty, GST, brokerage), slippage, freeze-quantity slicing, metrics (CAGR, Sharpe, Sortino,
Calmar, drawdown, win rate, profit factor…), grid/random optimisation and walk-forward with overfitting warnings, and Monte Carlo.

**Agents** — write a market view in plain English ("Bank Nifty will rally into the budget; invalidate if it closes below 55,000")
and an agent takes it through a transparent pipeline: it reads the view (direction, instruments, horizon, the condition that would
prove it wrong), **researches** it (trend, momentum, 200-day trend, RSI, ADX, realised vs implied volatility, put-call ratio, recent
news — each item marked *supports* / *contradicts*), drafts **rules** in the strategy DSL (long-only cash, intraday shorts, defined-risk
option spreads, iron condors or straddles depending on the view), **validates** them with a backtest plus in-sample/out-of-sample split
and a 500-path Monte Carlo into a 0–100 confidence score, and — after you launch it — **paper-trades or signals** it under a mandate
(capital, loss budget, term). While it runs it narrates every decision in a plain-English journal, compares live P&L with what the
backtest implied (drift), pauses itself when the thesis is invalidated or the loss budget is used, and stops when its term ends.
**Desks** combine agents into a portfolio (equal, inverse-volatility or confidence weights) with a combined equity curve, correlation
matrix and diversification ratio, and launch them together. Agents never trade real money on their own: going live is the normal
deploy flow with 2FA.

**Live** — paper, live (2FA + step-up code) or notify-only deployments; per-deployment risk limits; logs, orders and P&L streaming;
pause, resume, square-off and stop; a paper-trading desk; a user kill switch and a platform kill switch.

**Brokers** — connect your own account at **41 Indian brokers with public trading APIs** and trade from the app: Zerodha, Upstox,
Angel One, Dhan (+ sandbox), Fyers, Kotak Neo, ICICI Direct, 5paisa, Alice Blue, Groww, Paytm Money, Motilal Oswal, m.Stock, Samco,
IIFL Capital, Nuvama, INDmoney, HDFC Sky, HDFC Securities, Pocketful, Rupeezy, Arrow, Definedge, Firstock, Tradejini, Sahi, Nubra;
the Noren OMS brokers (Shoonya, Flattrade, Zebu, TradeSmart, or any other Noren broker by URL) and the Symphony XTS brokers (IIFL, 5paisa
XTS, Indiabulls, Wisdom Capital, Compositedge, Jainam, RMoney, or any other XTS broker by URL) — plus the default paper broker. A
connect wizard shows each broker's setup steps, the redirect URL to register and the right login (browser OAuth, TOTP auto-login,
pasted token, one-click key, or SMS/e-mail OTP). Each broker's **instrument master** is downloaded after login and every trading
morning so symbols, tokens, lot sizes and tick sizes map exactly (`NSE:SBIN`, `NFO:NIFTY29DEC2626000CE`, `MCX:CRUDEOIL16DEC26FUT`).
Credentials and sessions are AES-GCM encrypted per user; no request is ever sent to a broker without a session. Every order passes the
risk engine (kill switches, allow-lists, size and position caps, orders/minute, the SEBI orders/second threshold, daily loss), is
sliced at the exchange freeze quantity, tagged with an Algo-ID and written to a hash-chained audit log.

**Trade · API & webhooks · Action centre** — a trading desk for the paper account or any connected broker account: order ticket
(live orders unlock for 15 minutes with an authenticator code), funds, positions with square-off, AlgoDesk's order log and the
broker's own order book, trade book and holdings. **API keys** let TradingView, Chartink, Amibroker, Excel or Python place orders
through `POST /api/v1/placeorder` and friends (smart/target-position, basket, split, modify, cancel, cancel-all, close, order status,
books, funds) using the widely used OpenAlgo request format, so existing alert templates work after changing the URL. Keys are hashed,
shown once, paper or live (live needs a fresh 2FA code), optionally locked to source IPs, and can require one-click approval of every
order in the **Action centre**.

**Charts** — a full charting terminal in Analysis: 15 timeframes (1m … 4h, D, W, M, plus custom minutes, all aligned to
the 09:15 session open), 9 chart types (candles, hollow candles, Heikin Ashi, bars, line, area, baseline, Renko, line break),
32 indicators in resizable panes (moving averages, VWAP, Bollinger/Keltner/Donchian, Supertrend, SAR, Ichimoku, pivots, RSI,
MACD, Stochastic/Stoch RSI, ADX, CCI, ATR, MFI, OBV …), 13 drawing tools (trend lines, rays, horizontal/vertical lines,
rectangles, Fibonacci, parallel channel, price range, long/short position with R:R, text) with magnet, undo/redo, lock and
hide, compare symbols, 1/2/3/4-chart grids with symbol, timeframe and crosshair sync, bar replay, price alerts, watchlist,
quote and market depth, range buttons and go-to-date, screenshots and full screen. Layouts and drawings auto-save to your
account. Data streams live from **Upstox** once an access token is connected (Admin → Market data); otherwise charts run on
the simulated market and are clearly labelled SIMULATED.

**Analysis** — Market overview, option chain, arbitrage scanner (cash-futures, calendar, NSE-BSE, put-call parity), ratio spreads,
straddle/strangle, butterfly & condor, options strategy builder with what-if sliders, technical, fundamental, quant (VaR, regimes,
correlations, seasonality), pairs (cointegration, z-score) and a stock screener with saved screens and alerts. All have filters, CSV
export and Ask AI.

**News · Portfolio · Profile · Admin** — news with AI summaries, sentiment and calendars; consolidated portfolio (holdings, allocation,
risk, XIRR, strategy overlap, dividends); profile with account/KYC placeholder, subscription (Razorpay test mode), notifications
(in-app, email, Telegram, WhatsApp), appearance (colour-blind palette), privacy (consents, export, DPDP deletion); and a role-gated
admin console (users, billing, knowledge-base manager, health, platform kill switch, audit viewer, black-box RA reviews).

## Quick start

### Docker (recommended)

```bash
cp .env.example .env
make dev            # postgres (timescale + pgvector), redis, migrate+seed, api, worker, market-data, strategy-runner, web
```

Open <http://localhost:3000> and click **Try the demo account**. API docs: <http://localhost:8000/docs>.

Optional profiles: `docker compose --profile ollama up` (local LLM), `--profile observability` (Prometheus + Jaeger).

### Without Docker (Windows, macOS, Linux)

Requires Python 3.12+ with [uv](https://docs.astral.sh/uv/) and Node 22 with pnpm 10. The same two commands work in
PowerShell, Command Prompt, VS Code's terminal and any Unix shell:

```bash
uv sync                              # Python dependencies (first time only)
uv run python scripts/dev.py         # installs JS deps on first run, seeds the DB, starts API (:8000) + web (:3000)
```

Open <http://localhost:3000> once it prints **AlgoDesk is running**, and press `Ctrl+C` to stop both servers. The launcher
uses a local SQLite database (`var/algo.db`) and in-process workers, so nothing else needs to be installed. Useful flags:
`--reset` (fresh demo data), `--env-db` (use `DATABASE_URL`/`REDIS_URL` from `.env`, e.g. Postgres), `--api-only`.
`make dev-lite` runs the same launcher.

If a page shows *Can't reach the AlgoDesk API*, the backend is not running (or crashed): check the launcher's terminal.

### Live Upstox market data

Out of the box every screen runs on a realistic simulated market. To switch the whole platform to live NSE/BSE/MCX data:

1. Get an Upstox token: the **analytics token** (read-only, long-lived; recommended) from your Upstox developer account, or a
   daily access token from your Upstox app's login flow (it expires at 03:30 IST every day).
2. Log in as an admin → **Admin → Market data** → paste the token → **Verify & go live**. The token is checked against Upstox,
   encrypted, and charts, quotes, option chains, the screener, paper fills and strategy runners switch over immediately.
   (Alternatively set `DATA_MODE=live` and `UPSTOX_ANALYTICS_TOKEN=…` or `UPSTOX_ACCESS_TOKEN=…` in `.env` and restart.)
3. Open **Charts**: the badge changes from *Simulated data* to *Live · Upstox*. If a token may not open Upstox's WebSocket feed,
   prices update by polling quotes every 2 seconds instead.

Read COMPLIANCE.md §10 before showing exchange data to other users commercially.

### Connect your broker and trade live

1. Turn on two-factor authentication (**Profile → Security**). Live trading always needs it.
2. **Profile → Brokers → Add broker**, pick your broker and follow the steps shown. For browser-login brokers, create an app in the
   broker's developer portal and register the **redirect URL** the wizard shows (`{API_BASE_URL}/api/brokers/<broker>/callback`;
   it must be reachable from your browser, so use your public URL in production). Paste the app key/secret and save.
3. Click **Log in** (or follow the broker's own login page). Sessions last one trading day; log in each morning. The broker's
   instrument list downloads in the background (Tools → Instrument master shows progress and lets you look up how a symbol maps).
4. Register the server's static egress IP with your broker (SEBI requirement; see ARCHITECTURE.md → Static egress IP).
5. **Trade** → choose the account → enter an authenticator code to unlock live orders for 15 minutes → place orders, watch positions
   and the broker's own books. Or create an **API key** (Profile → API & webhooks) for TradingView / Python, optionally with approval
   in the **Action centre**.

Test the whole flow first with a paper API key, or with **Dhan (sandbox)** if you have a Dhan sandbox token.

### Accounts (development only)

| Account | Login | Notes |
|---|---|---|
| Demo trader | **Try the demo account** button, or `demo@algodesk.in` / `demo12345` | Pro plan, seeded strategies and backtests |
| Admin | `admin@algodesk.in` / `admin12345` | Admin console. Not created when `ENVIRONMENT=production`. |

## Configuration

All settings are environment variables documented in [`.env.example`](.env.example). The ones you are most likely to set:

| Integration | Variables | Without it |
|---|---|---|
| **LLM: "GPT-6 Luna"** (any OpenAI-compatible endpoint) | `LLM_PRIMARY_PROVIDER=openai_compat`, `LLM_PRIMARY_MODEL=gpt-6-luna`, `LLM_PRIMARY_BASE_URL`, `LLM_PRIMARY_API_KEY`, optional `LLM_CHEAP_MODEL` / `LLM_STRONG_MODEL` | Built-in offline assistant (rule-based, tool-using, cites sources) |
| Fallback LLMs | `ANTHROPIC_API_KEY`; `OLLAMA_ENABLED=true` (+ `ollama` compose profile); `LLM_FALLBACKS` | — |
| Embeddings | `EMBEDDING_PROVIDER=hashing\|openai_compat\|ollama` | Deterministic hashing embedder |
| Market data | Admin → Market data (paste an Upstox token), or `DATA_MODE=live` + `UPSTOX_ANALYTICS_TOKEN` / `UPSTOX_ACCESS_TOKEN` | Deterministic simulated market (history since 2019, live ticks, option chains), labelled SIMULATED |
| NSE data | `NSE_MCP_URL` (+ transport/key) | Mock NSE tools with the same surface |
| Brokers | Users connect their own accounts in Profile → Brokers; register `EGRESS_STATIC_IP` with each broker | Paper broker |
| Payments | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Simulated checkout (non-production) |
| Notifications | `SMTP_*`, `TELEGRAM_BOT_TOKEN`, `WHATSAPP_WEBHOOK_URL` | In-app only |
| Compliance | `ADVICE_ENABLED` (keep `false` without SEBI IA/RA registration), `ALGO_ID_PREFIX`, `ORDER_RATE_LIMIT_PER_SEC` | Safe defaults |

## Development

```bash
make test           # pytest (SQLite) + vitest
make e2e            # Playwright smoke tests (desktop + mobile) against running servers
make evals          # copilot evals (131 cases); CI requires --min-score 0.85
make lint typecheck # ruff + eslint, mypy + tsc
make migrate        # alembic upgrade head      ·  make seed  ·  make gen-api  ·  make docs-api
make zip            # package the repository as algo-platform.zip
```

Run the Python suite against Postgres with `TEST_DATABASE_URL=postgresql+asyncpg://…`. CI (`.github/workflows/ci.yml`) runs lint, type
checks, migrations up/down/up with `alembic check`, pytest on SQLite and Postgres, the evals gate, vitest, a production build, Playwright,
secret scanning, dependency audits and Docker builds.

## Documentation

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | System diagram, services, data flows (orders, copilot), security, broker licensing (OpenAlgo/AGPL), static egress IP, observability |
| [COMPLIANCE.md](COMPLIANCE.md) | SEBI retail-algo framework mapping, investment advice, market abuse, DPDP Act, payments, record keeping, go-live checklist |
| [docs/API.md](docs/API.md) | Auth, conventions, SSE and WebSocket protocols, and every endpoint (generated from OpenAPI) |
| [docs/STRATEGY_DSL.md](docs/STRATEGY_DSL.md) | Strategy DSL reference with examples |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Deployment, kill-switch procedure, key rotation, monitoring, backups, incident response |
| [DECISIONS.md](DECISIONS.md) | Every design decision and assumption made while building, with rationale |
| [evals/README.md](evals/README.md) | How the copilot is evaluated |
| [docs/AUDIT.md](docs/AUDIT.md) | Full product audit: what was tested, every defect found and how it was fixed |

## Repository layout

```
apps/web               Next.js 15 frontend (+ e2e/)
apps/api               FastAPI backend, WebSocket gateway, Alembic, seed, API tests
packages/py-common     shared settings, logging, bus/KV, crypto, time utils, metrics
packages/db            SQLAlchemy models, audit chain, DPDP purge
packages/api-client    generated TypeScript client
packages/ui            Tailwind preset + UI helpers
services/market-data   Upstox + mock providers, NSE MCP client, option maths, news parsing
services/broker-gateway  adapters for 10 brokers + paper, order router, risk engine, costs, kill switch
services/strategy-engine DSL, indicators, backtesters, live runner, dashboard analytics
services/ai-agent      LLM gateway, RAG, tools, guardrails, agent loop
services/jobs          arq worker and jobs (backtests, news, alerts, RAG, privacy)
evals/                 copilot eval cases + harness
infra/                 Prometheus config, Docker helpers
```

## Disclaimer

AlgoDesk is software for research, education and executing **your own** strategies through **your own** broker. It does not provide
investment advice. Trading in securities and derivatives involves substantial risk of loss; past or simulated performance does not
guarantee future results. Read [COMPLIANCE.md](COMPLIANCE.md) before operating the platform for other users.

No open-source license file is included; choose one before distributing. No AGPL code is included (see ARCHITECTURE.md → Broker
adapters & licensing).
