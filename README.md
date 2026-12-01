# Personal Multi-Asset Trading Journal

A private, multi-asset trading journal built from [trading_project_blueprint.pdf](./trading_project_blueprint.pdf), completing **Phases 0 through 7**:

- **Phase 0 — Foundation**: Monorepo (`apps/web` Next.js App Router + `apps/api` FastAPI), Argon2id owner setup & `HttpOnly` session cookies proxied same-origin via `/api/v1/[...path]`, strict staging/production config guards, redacted structured logs, MongoDB index bootstrap, and health/readiness probes.
- **Phase 1A & 1B — Core Journal & CSV/Excel Importer**: Multiple accounts (`hedging` & `netting` modes; `weighted_avg` & `fifo` cost basis), instrument registry, manual quick & multi-fill trade entry, versioned strategy playbooks & pre-trade plans, EXIF-stripped chart screenshots (`pre-trade`, `entry`, `in-trade`, `exit`, `post-trade`), timezone-aware P&L calendar, MT5/Exness XLSX & generic CSV import with deduplication, reconciliation, and batch rollback.
- **Phase 2 — Exness Read-Only Connector**: Ed25519 request signing (`EXN-*` headers), credential connectivity test, cursor-paginated incremental deal/order/snapshot sync, data quality dashboard, and separate deposit/withdrawal tracking.
- **Phase 3 — Deterministic Analytics Engine**: Exact `Decimal` P&L, fees, win rate, Profit Factor, Expectancy, R-multiple, SQN, Sharpe/Sortino, max drawdown, realized vs cash-flow equity curves, slippage, and click-through slice drill-downs.
- **Phase 4 — AI Trade Review & Vision Extraction**: Tool-free Gemini vision extraction (`response_schema` JSON + human confirmation), evidence-grounded trade reviews, encrypted per-user API key overrides, redaction, hashing cache, and daily/monthly spend caps.
- **Phase 5 — Psychology, Rules & Coaching Loop**: Versioned `goals_rules` (daily loss cap, max trades, routine targets), deterministic clean-day streaks, calendar breach badges, and two-stage natural-language AI Coach Q&A (`QueryPlan` -> deterministic Python aggregates -> grounded answer).
- **Phase 6 — Multi-Asset & Currency Expansion**: `fx_rates` CRUD + Frankfurter ECB sync (`USD` cross-triangulation), MAE/MFE prices & R-multiples, multi-leg options/futures strategy groups, FX-normalized analytics, printable HTML & pure-Python PDF reports.
- **Phase 7 — Candle Replay, What-If Simulator & Release Hardening**: Historical OHLC CSV & eligible Exness candle storage (`market_candles`), interactive SVG candlestick step replay with timestamp-aligned fills & deterministic What-If exits (visible provenance, licensing, fees/slippage & limitations), Fernet-encrypted `.json.gz.enc` backup export & restore verification, and a lease-locked MongoDB cron/worker (`app.worker`).

---

## Local Development Setup

### 1. Environment Variables
```bash
cp .env.example .env
```
In `apps/web`, create `apps/web/.env.local` if needed (defaults to `API_BASE_URL=http://localhost:8000`).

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

---

## Production Deployment Guide (Render + MongoDB Atlas + Cloudinary)

> **Important Security Rule**: Never deploy with development defaults. Staging and production **must** set `APP_ENV=production` (or `staging`) and use separate databases, Cloudinary product environments, and generated secrets. Do **not** set `NEXT_PUBLIC_` prefixes on backend URLs or API keys, and **never** expose `CLOUDINARY_API_SECRET` to the frontend.

### Step 1: Set Up MongoDB Atlas (Database)
1. Create a **MongoDB Atlas** cluster (M0 free tier works for personal use; M10+ adds automated snapshots).
2. Under **Database Access**, create a dedicated database user with read/write access on `trading_journal_prod` (strong random password).
3. Under **Network Access**:
   - Either add your Render workspace's **Static Outbound IPs** (recommended if using paid Render workspaces), **or** temporarily allow `0.0.0.0/0` only alongside strong TLS + SCRAM authentication.
4. Copy the SRV connection string (`MONGODB_URI`):
   ```text
   mongodb+srv://<db_user>:<db_password>@<cluster>.mongodb.net/?retryWrites=true&w=majority&appName=TradingJournal
   ```
5. Set `MONGODB_DB_NAME=trading_journal_prod`. FastAPI automatically creates all required indexes on startup (`ensure_indexes`).

### Step 2: Set Up Durable Media Storage (Cloudinary)
Render container disks are ephemeral across deploys—chart screenshots and scheduled encrypted backups are stored privately in **Cloudinary** using server-side authenticated uploads (`type="authenticated"`):
1. Create a **Cloudinary** account (separate product environments for staging vs production recommended).
2. From the **Cloudinary Dashboard -> API Keys**, copy:
   - `CLOUDINARY_CLOUD_NAME`
   - `CLOUDINARY_API_KEY`
   - `CLOUDINARY_API_SECRET` (keep server-side only; never expose to the browser)
3. Ensure **Strict Transformations / Authenticated delivery** remain enforced (FastAPI uploads with `type="authenticated"` and streams media through `/api/v1/media/{media_id}/file` after verifying user session and ownership).

### Step 3: Generate Required Cryptographic Secrets & API Keys
Run locally in Python (with `apps/api/.venv` active or `uv run python`) to generate strong production secrets:

1. **`SESSION_SECRET`** (used for session token HMAC & IP hashing, >= 32 chars):
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
2. **`CREDENTIALS_ENCRYPTION_KEY`** (32-byte urlsafe base64 Fernet key used to envelope-encrypt stored broker/AI keys and `.enc` backup archives):
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. **AI Provider API Keys** (optional, required only for Phase 4/5 AI features):
   - **Primary Vision & Coach**: Create a **Google Gemini API** key in Google AI Studio (`GEMINI_API_KEY`) -> default model `gemini-3.8-flash`.
   - **Optional Text Fallbacks**: `GROQ_API_KEY` (Groq Console) and/or `OPENROUTER_API_KEY` (OpenRouter).
   - *(Tip: You can also configure or rotate AI keys per user later inside **Settings -> AI Provider Settings**.)*
4. **Exness Read-Only API Credentials** (required only if syncing live Exness accounts):
   - In the Exness API Portal, create a **read-only** API key (never grant trading/order execution scopes!).
   - Generate an **Ed25519 private/public key pair** (PKCS8 PEM or base64 raw key), register the public key in Exness Key Management, and note:
     - `EXNESS_API_KEY`
     - `EXNESS_PRIVATE_KEY` (private key material — keep server-side only)
     - `EXNESS_ACCESS_POINT_URL` (e.g., `https://api.exness-api.com` or your account-specific Access Point host)
   - *(Note: If Exness IP allowlisting is enabled, use a Render plan/add-on with dedicated outbound IPs and register those exact IPs in Exness.)*

### Step 4: Deploy Services on Render
This repository includes a ready-to-use Render Blueprint in [render.yaml](./render.yaml):

1. Push the repository to GitHub/GitLab and click **New -> Blueprint** in Render, selecting this repo and branch.
2. Render creates:
   - **`trading-journal-api`** (Python Web Service, `rootDir: apps/api`, build: `pip install uv && uv sync --frozen --no-dev`, start: `uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check: `/api/v1/health`)
   - **`trading-journal-web`** (Node Web Service, `rootDir: apps/web`, build: `npm ci && npm run build`, start: `npm run start -- -p $PORT`)
   - **`trading-journal-cron`** *(optional paid Render Cron Job)* running `uv run python -m app.worker --once` daily (`0 2 * * *`) for FX sync, Exness incremental sync, and encrypted Cloudinary backups. *(If deploying without Render Cron, remove that block from `render.yaml` and trigger syncs/backups directly from the UI.)*
3. Configure **Environment Variables** in Render Dashboard:

   **For `trading-journal-api` (and `trading-journal-cron`):**
   | Variable | Required | Value / Notes |
   | --- | --- | --- |
   | `APP_ENV` | Yes | `production` |
   | `LOG_LEVEL` | Yes | `INFO` |
   | `ALLOW_OPEN_REGISTRATION` | Yes | `false` (private single-owner journal) |
   | `MONGODB_URI` | Yes | MongoDB Atlas SRV URI |
   | `MONGODB_DB_NAME` | Yes | `trading_journal_prod` |
   | `SESSION_SECRET` | Yes | 48+ char random secret (auto-generated in `render.yaml` on API; copy exact value to Cron) |
   | `CREDENTIALS_ENCRYPTION_KEY` | Yes | Generated Fernet key (must match between API & Cron!) |
   | `ALLOWED_ORIGINS` | Yes | Frontend URL, e.g. `https://trading-journal-web.onrender.com` (or your custom domain `https://journal.yourdomain.com`, NO wildcard `*`) |
   | `CLOUDINARY_CLOUD_NAME` | Yes | Cloudinary Cloud Name |
   | `CLOUDINARY_API_KEY` | Yes | Cloudinary API Key |
   | `CLOUDINARY_API_SECRET` | Yes | Cloudinary API Secret (server-side only; never expose to frontend) |
   | `BOOTSTRAP_OWNER_EMAIL` | Recommended | Owner email to auto-seed on first startup if `users` is empty |
   | `BOOTSTRAP_OWNER_PASSWORD` | Recommended | Strong password for initial owner login |
   | `BOOTSTRAP_OWNER_TIMEZONE` | Optional | e.g. `Asia/Kolkata` or `UTC` |
   | `BOOTSTRAP_OWNER_BASE_CURRENCY` | Optional | e.g. `USD`, `INR`, `EUR` |
   | `GEMINI_API_KEY` | Optional | Google Gemini API key |
   | `AI_DEFAULT_PROVIDER` | Optional | `gemini` (or `groq` / `openrouter`) |
   | `AI_DEFAULT_MODEL` | Optional | `gemini-3.8-flash` |
   | `AI_DAILY_COST_CAP_USD` | Optional | `2.00` |
   | `AI_MONTHLY_COST_CAP_USD` | Optional | `25.00` |
   | `GROQ_API_KEY` / `OPENROUTER_API_KEY` | Optional | Optional fallback providers |
   | `EXNESS_API_KEY` / `EXNESS_PRIVATE_KEY` | Optional | Read-only Exness API key & Ed25519 key |
   | `EXNESS_ACCESS_POINT_URL` | Optional | `https://api.exness-api.com` |

   **For `trading-journal-web`:**
   | Variable | Required | Value / Notes |
   | --- | --- | --- |
   | `NODE_ENV` | Yes | `production` |
   | `API_BASE_URL` | Yes | Full HTTPS URL of `trading-journal-api` (e.g., `https://trading-journal-api.onrender.com`) — server-only proxy target so `HttpOnly` cookies remain same-origin on `*.onrender.com`! |

### Step 5: Post-Deploy Verification Checklist
1. Check `https://<your-web-domain>/api/v1/health/ready` -> confirm `database: "ok"`, `indexes_ready: true`, `encryption_configured: true`.
2. Visit `https://<your-web-domain>` -> sign in with `BOOTSTRAP_OWNER_EMAIL` / `BOOTSTRAP_OWNER_PASSWORD` (or complete `/setup` if bootstrap vars were omitted).
3. In **Settings**:
   - Confirm Backend Readiness Checks are all green.
   - Upload/download/delete a test chart screenshot in **Journal** to confirm Cloudinary storage survives redeploys.
   - Click **Download Encrypted Backup (.enc)** and run **Verify .enc Archive Restore** to verify backup encryption and checksums.

---

## Running Automated Verification Suites

```bash
# Backend
cd apps/api
uv run ruff check src tests
uv run mypy src
uv run pytest -v

# Frontend
cd apps/web
npm run lint
npm run typecheck
npm test
npm run build
```
