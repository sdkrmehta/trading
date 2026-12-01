# Personal Multi-Asset Trading Journal

A private, multi-asset trading journal built from [trading_project_blueprint.pdf](./trading_project_blueprint.pdf), completing **Phases 0 through 7**, unified into **one Docker deployment** behind **one public URL** on Render:

- **Phase 0 — Foundation**: Monorepo (`apps/web` Next.js App Router + `apps/api` FastAPI), Argon2id owner setup & `HttpOnly` session cookies proxied same-origin via `/api/v1/[...path]`, strict staging/production config guards, redacted structured logs, MongoDB index bootstrap, and health/readiness probes.
- **Phase 1A & 1B — Core Journal & CSV/Excel Importer**: Multiple accounts (`hedging` & `netting` modes; `weighted_avg` & `fifo` cost basis), instrument registry, manual quick & multi-fill trade entry, versioned strategy playbooks & pre-trade plans, EXIF-stripped chart screenshots (`pre-trade`, `entry`, `in-trade`, `exit`, `post-trade`), timezone-aware P&L calendar, MT5/Exness XLSX & generic CSV import with deduplication, reconciliation, and batch rollback.
- **Phase 2 — Exness Read-Only Connector**: Ed25519 request signing (`EXN-*` headers), credential connectivity test, cursor-paginated incremental deal/order/snapshot sync, data quality dashboard, and separate deposit/withdrawal tracking.
- **Phase 3 — Deterministic Analytics Engine**: Exact `Decimal` P&L, fees, win rate, Profit Factor, Expectancy, R-multiple, SQN, Sharpe/Sortino, max drawdown, realized vs cash-flow equity curves, slippage, and click-through slice drill-downs.
- **Phase 4 — AI Trade Review & Vision Extraction**: Tool-free Gemini vision extraction (`response_schema` JSON + human confirmation), evidence-grounded trade reviews, encrypted per-user API key overrides, redaction, hashing cache, and daily/monthly spend caps.
- **Phase 5 — Psychology, Rules & Coaching Loop**: Versioned `goals_rules` (daily loss cap, max trades, routine targets), deterministic clean-day streaks, calendar breach badges, and two-stage natural-language AI Coach Q&A (`QueryPlan` -> deterministic Python aggregates -> grounded answer).
- **Phase 6 — Multi-Asset & Currency Expansion**: `fx_rates` CRUD + Frankfurter ECB sync (`USD` cross-triangulation), MAE/MFE prices & R-multiples, multi-leg options/futures strategy groups, FX-normalized analytics, printable HTML & pure-Python PDF reports.
- **Phase 7 — Candle Replay, What-If Simulator & Release Hardening**: Historical OHLC CSV & eligible Exness candle storage (`market_candles`), interactive SVG candlestick step replay with timestamp-aligned fills & deterministic What-If exits (visible provenance, licensing, fees/slippage & limitations), Fernet-encrypted `.json.gz.enc` backup export & restore verification, and a lease-locked MongoDB cron/worker (`app.worker`).

---

## Unified Single-Deployment Architecture

All runtime components ship in **one Docker image** ([Dockerfile](./Dockerfile)) and deploy as **one Render Web Service** ([render.yaml](./render.yaml)):

- **Next.js Frontend (`apps/web`)**: Listens publicly on `$PORT` (default `3000`) and proxies all `/api/v1/*` requests internally to `http://127.0.0.1:${INTERNAL_API_PORT}` (`8000`) via `apps/web/src/app/api/v1/[...path]/route.ts`.
- **FastAPI Backend (`apps/api`)**: Listens strictly on loopback `127.0.0.1:${INTERNAL_API_PORT}` with trusted proxy headers enabled.
- **Background Worker (`app.worker`)**: Runs inside the same container via Supervisor ([docker/supervisord.conf](./docker/supervisord.conf)), executing daily scheduled maintenance (`0 2 * * *` in `UTC` by default: Frankfurter FX sync, Exness incremental sync, encrypted Cloudinary backup) with MongoDB unique slot deduplication, lease locking, missed-run catchup, and exponential retry backoff.

---

## Local Development Setup

### 1. Centralized Environment Variables
Copy the single canonical environment template at the repository root:
```bash
cp .env.example .env
```
In local development, `apps/api` automatically reads `../../.env` and `apps/web` defaults `API_BASE_URL` to `http://127.0.0.1:8000`.

### 2. Start Local MongoDB
```bash
docker compose up -d
```

### 3. Start Backend (`apps/api`)
```bash
cd apps/api
uv sync --dev
# (or: pip install -r requirements.txt)
uv run uvicorn app.main:app --reload --port 8000
```

### 4. Start Frontend (`apps/web`)
```bash
cd apps/web
npm install
npm run dev
```
Open `http://localhost:3000`. On an empty database, `/setup` creates the owner account; afterward `/login` signs in.

### 5. Optional: Run Integrated Background Worker Locally
```bash
cd apps/api
# Daemon mode (cron-scheduled loop):
uv run python -m app.worker
# Single one-shot cycle:
uv run python -m app.worker --once
```

---

## Production Deployment (Single Render Web Service)

Follow the complete step-by-step instructions in **[RENDER_DEPLOYMENT.md](./RENDER_DEPLOYMENT.md)** to deploy directly from `https://github.com/sdkrmehta/trading.git` using [render.yaml](./render.yaml) and [Dockerfile](./Dockerfile).

---

## Running Automated Verification Suites

```bash
# Backend lint, typecheck & pytest
cd apps/api
uv run ruff check src tests
uv run mypy src
uv run pytest -v

# Frontend lint, typecheck, unit tests & production build
cd apps/web
npm run lint
npm run typecheck
npm test
npm run build
```
