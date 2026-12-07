# Unified Render Deployment Guide — Personal Multi-Asset Trading Journal

This guide covers deploying the entire **Personal Multi-Asset Trading Journal** (Next.js frontend, FastAPI backend, and lease-locked background scheduler/worker) from **`https://github.com/sdkrmehta/trading.git`** as **ONE Render Web Service** inside **ONE Docker container** behind **ONE public application URL** with **ONE centralized environment-variable configuration**.

No separate frontend service, backend service, or Render Cron Job is required.

---

## Architecture Overview

Inside the single Docker container managed by Supervisor (`/app/docker/supervisord.conf`):

1. **Startup Preflight (`app.core.preflight`)**: Validates all required environment variables and formats before launching any runtime processes.
2. **FastAPI Backend (`api`)**: Runs internally on loopback `127.0.0.1:${INTERNAL_API_PORT}` (default `8000`) with trusted proxy header support (`--proxy-headers --forwarded-allow-ips=127.0.0.1`). It is **never exposed on a public port**.
3. **Next.js Frontend (`web`)**: Runs standalone Node server (`server.js`) on `0.0.0.0:${PORT}` (Render's single public HTTP port). All browser requests hit the single public domain, and `/api/v1/[...path]` proxies API calls internally over `127.0.0.1` while forwarding `Cookie`, `Set-Cookie`, `Origin`, `Referer`, and proxy headers.
4. **Background Scheduler & Worker (`worker`)**: Runs inside the same container (`python -m app.worker`) on a cron schedule (`0 2 * * *` in `UTC` by default). Uses a MongoDB partial unique index (`uq_jobs_schedule_key`) and atomic leases (`find_one_and_update`) so zero-downtime deploy overlaps and restarts **never** trigger duplicate runs, while missed daily slots catch up once on startup when `WORKER_RUN_MISSED_ON_STARTUP=true`.

---

## A. Render Service Creation

You can deploy either via **Render Blueprint** (`render.yaml` — fastest) or manually via **Render Web Service** in the dashboard.

### Option 1: Deploy via Render Blueprint (`render.yaml`)

1. Sign in to the [Render Dashboard](https://dashboard.render.com/).
2. Click **New +** -> **Blueprint**.
3. Connect your GitHub account and select repository **`sdkrmehta/trading`** (`https://github.com/sdkrmehta/trading.git`).
4. Select branch **`main`**.
5. Render automatically detects `/render.yaml`, creating **one** Docker Web Service named `trading-journal`.
6. Fill in the prompted `sync: false` secrets (listed in Section B), then click **Apply** / **Deploy**.

### Option 2: Manual Web Service Creation in Render Dashboard

1. Click **New +** -> **Web Service**.
2. Choose **Build and deploy from a Git repository** and connect **`https://github.com/sdkrmehta/trading.git`**.
3. Configure the exact service settings:
   - **Name**: `trading-journal` (or your preferred name)
   - **Region**: Choose the region closest to your MongoDB Atlas cluster (e.g., `Oregon (US West)`, `Frankfurt`, or `Singapore`)
   - **Branch**: `main`
   - **Root Directory**: *(leave blank — repository root `.`)*
   - **Runtime / Language**: `Docker`
   - **Dockerfile Path**: `./Dockerfile`
   - **Docker Build Context Directory**: `.`
   - **Instance Type / Plan**: `Starter` (recommended for always-on daily `02:00 UTC` background sync & backups; see plan notes below)
   - **Auto-Deploy**: `Yes` (rebuilds and deploys automatically on push to `main`)
4. Expand **Advanced** and set:
   - **Health Check Path**: `/api/v1/health`
5. Under **Environment Variables**, add the variables from Section B below, then click **Create Web Service**.

### Render Plan Considerations

- **Starter Plan (Recommended)**: Remains always-on, executes the daily `02:00 UTC` FX sync, incremental Exness sync, and encrypted Cloudinary backup reliably on schedule, and gives instant page loads.
- **Free Plan**: Spins down after 15 minutes of inactivity (30–50s cold start on wake). If asleep at `02:00 UTC`, `WORKER_RUN_MISSED_ON_STARTUP=true` automatically catches up the missed daily slot **once** on the next wake-up. Free instances are suitable for testing, not guaranteed scheduled uptime.
- **Outbound Static IPs**: Standard Starter/Free services share dynamic outbound IPs. Dedicated static outbound IPs require paid Render workspace tiers/add-ons; keep this in mind for MongoDB Atlas and Exness IP allowlists (see Section C).

---

## B. Complete Environment-Variable Reference

> **Important Security Rules**
> - **Never** prefix backend URLs, database URIs, or secrets with `NEXT_PUBLIC_`.
> - Note the exact variable names used in the codebase: **`MONGODB_DB_NAME`** (not `MONGODB_DATABASE`) and **`CREDENTIALS_ENCRYPTION_KEY`** (not `ENCRYPTION_KEY`).
> - All configuration below lives in **one** place: your single `trading-journal` Web Service -> **Environment** tab in Render.

### 1. Variables You Must Manually Provide / Review in Render

At minimum, supply these before deploying:
- **Required**: `MONGODB_URI`, `CREDENTIALS_ENCRYPTION_KEY`, `SESSION_SECRET` (auto-generated if using `render.yaml`), `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.
- **Recommended**: `BOOTSTRAP_OWNER_EMAIL`, `BOOTSTRAP_OWNER_PASSWORD`, `BOOTSTRAP_OWNER_TIMEZONE`, `BOOTSTRAP_OWNER_BASE_CURRENCY` (if omitted, create the owner interactively at `/setup` after deploy).
- **Optional Integrations**: `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `EXNESS_API_KEY`, `EXNESS_PRIVATE_KEY`, `ALLOWED_ORIGINS` (only needed if using a custom domain).

### 2. Full Environment-Variable Table (All Source-Code Variables)

| Variable | Required/Optional | Purpose | Where to obtain the value | Example format |
|---|---|---|---|---|
| `APP_ENV` | Required | Controls strict production security guards, HSTS, OpenAPI hiding, and cookie defaults | Set directly in Render (`production` or `staging`) | `production` |
| `NODE_ENV` | Required | Enables Next.js production mode | Set directly in Render | `production` |
| `MONGODB_URI` | Required | MongoDB Atlas SRV connection string (kept server-side only) | MongoDB Atlas -> Database -> Connect -> Drivers (Python) | `mongodb+srv://trader:<password>@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority&appName=TradingJournal` |
| `MONGODB_DB_NAME` | Required | Target MongoDB database name (default `trading_journal_dev`) | Choose your prod database name | `trading_journal_prod` |
| `SESSION_SECRET` | Required | Keyed HMAC-SHA256 secret for opaque session tokens & IP hashing (>= 32 chars) | Render `generateValue: true` or Section D Python command | `xK9vP2mQ8rT5wZ1bN4cY7hJ0lF3sD6gA9uE2iO5pL8k` |
| `CREDENTIALS_ENCRYPTION_KEY` | Required | 32-byte urlsafe base64 Fernet key encrypting stored API/Exness keys & `.enc` backups | Generate locally using Section D Fernet command (save a backup copy safely!) | `9xK2mP7qR4tV8wZ1bN5cY0hJ3lF6sD9gA2uE4iO7pL0k=` |
| `CLOUDINARY_CLOUD_NAME` | Required *(for screenshots & cloud backups)* | Cloudinary product environment cloud name | Cloudinary Dashboard -> Programmable Media -> API Keys | `dxy12abc3` |
| `CLOUDINARY_API_KEY` | Required *(for screenshots & cloud backups)* | Cloudinary server-side API key | Cloudinary Dashboard -> API Keys | `123456789012345` |
| `CLOUDINARY_API_SECRET` | Required *(for screenshots & cloud backups)* | Cloudinary server-side API secret (`type="authenticated"` uploads & signed URLs) | Cloudinary Dashboard -> API Keys | `AbCdEfGhIjKlMnOpQrStUvWxYz` |
| `ALLOWED_ORIGINS` | Optional *(auto-uses `RENDER_EXTERNAL_URL` if blank)* | Comma-separated browser origins allowed by CORS & CSRF Origin/Referer checks (no `*`) | Leave blank on `*.onrender.com`, or set custom domain(s) | `https://journal.yourdomain.com` |
| `APP_PUBLIC_URL` | Optional | Explicit canonical public origin if not using `ALLOWED_ORIGINS` | Your custom domain URL | `https://journal.yourdomain.com` |
| `RENDER_EXTERNAL_URL` | Automatic *(Render-injected)* | Auto-supplied by Render; used as fallback origin if `ALLOWED_ORIGINS` is blank | Automatically provided by Render at runtime | `https://trading-journal.onrender.com` |
| `PORT` | Automatic *(Render-injected)* | Public HTTP port Next.js listens on (default `3000` locally) | Automatically provided by Render (typically `10000`) | `10000` |
| `INTERNAL_API_PORT` | Optional *(default `8000`)* | Internal loopback port where FastAPI listens (`127.0.0.1` only) | Safe default `8000` | `8000` |
| `API_BASE_URL` | Optional *(auto-derived inside container)* | Server-side Next.js proxy target (`http://127.0.0.1:${INTERNAL_API_PORT}`) | Auto-set by `docker/entrypoint.sh`; never expose with `NEXT_PUBLIC_` | `http://127.0.0.1:8000` |
| `APP_NAME` | Optional *(default `Trading Journal API`)* | Application display name returned by `/api/v1/health` | Static config | `Trading Journal API` |
| `APP_VERSION` | Optional *(default `0.1.0`)* | Application version string returned by `/api/v1/health` | Static config | `0.1.0` |
| `LOG_LEVEL` | Optional *(default `INFO`)* | Python structlog verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) | Static config | `INFO` |
| `LOG_FORMAT` | Optional *(auto `json` in prod)* | Log formatter (`json` or `console`) | Static config | `json` |
| `SESSION_COOKIE_NAME` | Optional *(default `tj_session`)* | HttpOnly session cookie name | Static config | `tj_session` |
| `SESSION_TTL_HOURS` | Optional *(default `168`)* | Session expiration window in hours (`1`–`720`) | Static config | `168` |
| `COOKIE_SECURE` | Optional *(auto `true` in prod)* | Override `Secure` cookie flag (`false` only for local HTTP Docker testing) | Leave blank in Render (`true` in prod) | `true` |
| `AUTH_RATE_LIMIT_MAX_ATTEMPTS` | Optional *(default `10`)* | Max login/setup attempts per sliding window (`1`–`200`) | Static config | `10` |
| `AUTH_RATE_LIMIT_WINDOW_SECONDS` | Optional *(default `300`)* | Auth rate-limiter sliding window in seconds (`10`–`3600`) | Static config | `300` |
| `HEAVY_RATE_LIMIT_MAX_ATTEMPTS` | Optional *(default `60`)* | Max heavy AI/upload/import/export requests per window (`1`–`2000`) | Static config | `60` |
| `HEAVY_RATE_LIMIT_WINDOW_SECONDS` | Optional *(default `60`)* | Heavy endpoint rate-limiter window in seconds (`5`–`3600`) | Static config | `60` |
| `ALLOW_OPEN_REGISTRATION` | Optional *(default `false`)* | Allow public `/api/v1/auth/register` signups (`false` for private single-owner use) | Static config | `false` |
| `BOOTSTRAP_OWNER_EMAIL` | Optional | Auto-creates initial owner on startup when `users` has 0 docs; when matching an existing owner, enables `BOOTSTRAP_OWNER_PASSWORD` sync on startup | Your owner email address | `trader@example.com` |
| `BOOTSTRAP_OWNER_PASSWORD` | Optional | Initial owner password (min 10 chars; paired with `BOOTSTRAP_OWNER_EMAIL`). Changing it in Render updates the matching owner's password on redeploy and revokes old sessions | Choose strong unique password (>= 10 chars) | `StrongPassphrase!2026` |
| `BOOTSTRAP_OWNER_TIMEZONE` | Optional *(default `UTC`)* | IANA timezone assigned to bootstrapped owner | Standard IANA TZ name | `Asia/Kolkata` |
| `BOOTSTRAP_OWNER_BASE_CURRENCY` | Optional *(default `USD`)* | 3-letter ISO base reporting currency for bootstrapped owner | Standard ISO-4217 3-letter code | `USD` |
| `BOOTSTRAP_OWNER_RESET` | Optional *(default `false`)* | **Full emergency reset:** force-overwrites existing owner email, timezone, base currency, and password (even if email changed) and clears sessions; revert to `false` afterward | Static config | `false` |
| `AI_DEFAULT_PROVIDER` | Optional *(default `gemini`)* | Default AI provider (`gemini`, `groq`, or `openrouter`) | Static choice | `gemini` |
| `AI_DEFAULT_MODEL` | Optional *(default `gemini-3.8-flash`)* | Default model ID for the selected AI provider | Provider model catalog | `gemini-3.8-flash` |
| `GEMINI_API_KEY` | Optional | Google Gemini API key for chart vision extraction, trade reviews & AI Coach | Google AI Studio -> Get API key | `AIzaSy...` |
| `GEMINI_API_BASE_URL` | Optional *(default Google endpoint)* | Base URL for Gemini REST API | Default `https://generativelanguage.googleapis.com` | `https://generativelanguage.googleapis.com` |
| `GROQ_API_KEY` | Optional | Groq API key for optional fast text/vision fallback | Groq Console -> API Keys | `gsk_...` |
| `GROQ_API_BASE_URL` | Optional *(default Groq endpoint)* | Base URL for Groq OpenAI-compatible API | Default `https://api.groq.com/openai/v1` | `https://api.groq.com/openai/v1` |
| `OPENROUTER_API_KEY` | Optional | OpenRouter API key for optional multi-model routing | OpenRouter -> Keys | `sk-or-v1-...` |
| `OPENROUTER_API_BASE_URL` | Optional *(default OpenRouter endpoint)* | Base URL for OpenRouter OpenAI-compatible API | Default `https://openrouter.ai/api/v1` | `https://openrouter.ai/api/v1` |
| `AI_DAILY_COST_CAP_USD` | Optional *(default `2.00`)* | Default daily AI spend cap per user in USD | Budget preference | `2.00` |
| `AI_MONTHLY_COST_CAP_USD` | Optional *(default `25.00`)* | Default monthly AI spend cap per user in USD | Budget preference | `25.00` |
| `AI_REQUEST_TIMEOUT_SECONDS` | Optional *(default `45.0`)* | HTTP timeout in seconds for AI provider calls (`5.0`–`180.0`) | Static config | `45` |
| `EXNESS_API_KEY` | Optional | Exness read-only API key (only needed if using `env_vars` credential mode) | Exness Personal Area -> API Key Management | `exn_live_...` |
| `EXNESS_PRIVATE_KEY` | Optional | Ed25519 private key (PKCS8 PEM, 64-char hex seed, or base64) paired with `EXNESS_API_KEY` | Generated locally; public key registered in Exness | `-----BEGIN PRIVATE KEY-----...-----END PRIVATE KEY-----` |
| `EXNESS_ACCESS_POINT_URL` | Optional *(default `https://api.exness-api.com`)* | Exness API host URL | Exness API portal / account settings | `https://api.exness-api.com` |
| `WORKER_ENABLED` | Optional *(default `true`)* | Enables (`true`) or idles (`false`) the integrated background scheduler | Static config | `true` |
| `WORKER_SCHEDULE_CRON` | Optional *(default `0 2 * * *`)* | 5-field POSIX cron expression for daily FX sync, Exness sync, & encrypted backups | Standard cron syntax | `0 2 * * *` |
| `WORKER_TIMEZONE` | Optional *(default `UTC`)* | IANA timezone in which `WORKER_SCHEDULE_CRON` is evaluated | Standard IANA TZ name | `UTC` |
| `WORKER_POLL_INTERVAL_SECONDS` | Optional *(default `60`)* | Worker wake-up polling interval in seconds (`10`–`3600`) | Static config | `60` |
| `WORKER_JOB_LEASE_SECONDS` | Optional *(default `600`)* | Lease duration in seconds protecting against concurrent job execution (`60`–`3600`) | Static config | `600` |
| `WORKER_MAX_RETRIES` | Optional *(default `3`)* | Retry attempts with exponential backoff on transient worker failure (`1`–`10`) | Static config | `3` |
| `WORKER_RETRY_BACKOFF_SECONDS` | Optional *(default `300`)* | Base retry backoff delay in seconds (`30`–`3600`) | Static config | `300` |
| `WORKER_RUN_MISSED_ON_STARTUP` | Optional *(default `true`)* | Catch up today's missed daily slot once on startup if container was offline at scheduled time | Static config | `true` |
| `NEXT_TELEMETRY_DISABLED` | Automatic *(Dockerfile)* | Disables anonymous Next.js telemetry (`1`) | Set in `Dockerfile` | `1` |
| `TEST_MONGODB_URI` | Test-only *(CI / pytest)* | Optional real MongoDB URI for integration test runs (not used at runtime) | GitHub Actions CI or local test shell | `mongodb://localhost:27017` |
| `TEST_MONGODB_DB_NAME` | Test-only *(CI / pytest)* | Temporary database prefix for integration test runs (not used at runtime) | GitHub Actions CI or local test shell | `trading_journal_ci_test` |

---

## C. External Service Setup

### 1. MongoDB Atlas (Primary Database)
1. Create a **MongoDB Atlas** cluster (M0 Free tier works well for personal journaling; M10+ adds automated cloud snapshots).
2. Under **Database Access**:
   - Create a dedicated database user (e.g., `tj_app_user`) with **Read and write to any database** (or scoped to `trading_journal_prod`) and a strong random password (avoid special URL characters like `@`, `:`, `/` or URL-encode them).
3. Under **Network Access**:
   - Render Free/Starter Web Services use **dynamic outbound IPs** unless you have a paid Render tier with **Static Outbound IPs** (listed in your Render service -> **Connect** -> **Outbound**).
   - If you have Render Static Outbound IPs: add each exact IP/CIDR in MongoDB Atlas **Network Access**.
   - If you do not have Static Outbound IPs: allow `0.0.0.0/0` in MongoDB Atlas **Network Access** and rely on Atlas's enforced TLS + strong SCRAM credentials (and rotate DB passwords periodically).
4. Under **Database -> Connect -> Drivers (Python)**:
   - Copy the `mongodb+srv://...` connection string and paste it into **`MONGODB_URI`** in Render.
   - Set **`MONGODB_DB_NAME`** to `trading_journal_prod`.
   - FastAPI and the background worker automatically create all MongoDB indexes on startup (`ensure_indexes`).

### 2. Cloudinary (Screenshots & Encrypted Backups)
Render container filesystems are ephemeral and reset on every redeploy. Chart screenshots and scheduled daily encrypted backups are stored privately in **Cloudinary** using server-side authenticated uploads (`type="authenticated"`):
1. Sign up or log in to [Cloudinary](https://cloudinary.com/).
2. Use a dedicated Product Environment for production (separate from staging/dev).
3. Go to **Settings -> API Keys** (or Dashboard **Product Environment Credentials**) and copy:
   - **Cloud Name** -> **`CLOUDINARY_CLOUD_NAME`**
   - **API Key** -> **`CLOUDINARY_API_KEY`**
   - **API Secret** -> **`CLOUDINARY_API_SECRET`**
4. Never place these credentials in browser code or `NEXT_PUBLIC_` variables. All uploads, deletes, and downloads route through authenticated FastAPI endpoints (`/api/v1/media/*`), and daily encrypted `.json.gz.enc` backups are uploaded under `backups/<user_id>/...`.

### 3. Google Gemini (Primary AI Vision & Coach)
1. Open [Google AI Studio](https://aistudio.google.com/) and create an API key.
2. Add it to Render as **`GEMINI_API_KEY`**, with **`AI_DEFAULT_PROVIDER=gemini`** and **`AI_DEFAULT_MODEL=gemini-3.8-flash`**.
3. You can also update or override API keys and spend caps (`AI_DAILY_COST_CAP_USD`, `AI_MONTHLY_COST_CAP_USD`) per user later inside the app under **Settings -> AI Provider Settings** (stored envelope-encrypted in MongoDB using `CREDENTIALS_ENCRYPTION_KEY`).

### 4. Groq & OpenRouter (Optional AI Providers)
- **Groq**: Create a key in [Groq Console](https://console.groq.com/keys) and set **`GROQ_API_KEY`**.
- **OpenRouter**: Create a key in [OpenRouter](https://openrouter.ai/keys) and set **`OPENROUTER_API_KEY`**.
- You can switch providers/models per request or in **Settings -> AI Provider Settings**.

### 5. Exness Read-Only API (Optional Automated Broker Sync)
1. In your Exness Personal Area / API Portal, create a **read-only** API key (never grant trading/order placement permissions).
2. Generate an Ed25519 key pair (see Section D) and register the **public key** in Exness Key Management.
3. Choose one of two credential storage modes:
   - **`encrypted_db` (Recommended)**: Enter your API key and Ed25519 private key directly inside the web UI at **Connections -> Exness Connector**; FastAPI encrypts them at rest using `CREDENTIALS_ENCRYPTION_KEY`.
   - **`env_vars`**: Set **`EXNESS_API_KEY`**, **`EXNESS_PRIVATE_KEY`**, and **`EXNESS_ACCESS_POINT_URL`** (`https://api.exness-api.com` or your account-specific host) in Render Environment Variables.
4. **IP Allowlist Note**: If you enable IP allowlisting in Exness, you must use a Render plan with **Static Outbound IPs** and add those exact Render outbound IPs to Exness.

### 6. Frankfurter ECB FX Reference Rates
- FX synchronization (`POST /api/v1/fx-rates/sync` and daily `02:00 UTC` worker sync) calls `https://api.frankfurter.dev/v1/latest`.
- **No API key is required**; it only needs standard outbound HTTPS access from Render.

---

## D. Secret Generation

Run these commands locally (with Python 3.11+ or inside `apps/api` using `uv run python`) to generate production-grade cryptographic secrets matching the exact formats validated by `app.core.config.Settings`:

### 1. Generate `SESSION_SECRET` (>= 32 chars)
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 2. Generate `CREDENTIALS_ENCRYPTION_KEY` (32-byte urlsafe base64 Fernet key)
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
> **CRITICAL & Key Rotation**: Back up your `CREDENTIALS_ENCRYPTION_KEY` in a password manager! To rotate keys without downtime, set `CREDENTIALS_ENCRYPTION_KEY=<NEW_FERNET_KEY>,<OLD_FERNET_KEY>` (comma-separated): new encryptions and `.enc` backups use the primary (first) key, while existing encrypted broker/AI credentials and `.enc` archives remain decryptable under any key in the list.

### 3. Generate Optional Ed25519 Key Pair (for Exness API)
```bash
python -c "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; from cryptography.hazmat.primitives import serialization; k = Ed25519PrivateKey.generate(); print('PRIVATE (PKCS8 PEM):\n' + k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()); print('PUBLIC (PEM):\n' + k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode())"
```

---

## E. Deployment & Post-Deploy Verification

### 1. Save Environment Variables & Trigger Deployment
1. In Render Dashboard -> **`trading-journal`** -> **Environment**:
   - Add or update all required and optional variables from Section B.
   - Click **Save, rebuild, and deploy** (or **Manual Deploy -> Deploy latest commit**).

### 2. Inspect Build & Runtime Logs
1. Open the **Logs** tab in Render while deploying:
   - **Build logs** should complete both `web-builder` (`npm ci` + `npm run build` producing Next.js standalone bundle) and `api-builder` (`uv sync --frozen --no-dev`), then copy them into the `python:3.11-slim-bookworm` runtime image.
   - **Runtime logs** should show:
     - `Environment preflight check passed` (with boolean flags for integrations, zero secrets printed)
     - Supervisor spawning `api`, `web`, `worker`, and `critical_monitor`
     - `Application startup complete` (FastAPI + MongoDB indexes verified)
     - `Unified background scheduler started` (`cron="0 2 * * *"`, `timezone="UTC"`)

### 3. Verify Frontend, Backend Health, & Database Connectivity
1. **Liveness Probe (Next.js -> FastAPI internal proxy)**:
   Open `https://<your-render-domain>/api/v1/health` -> expect HTTP `200` with `{"status":"ok",...,"environment":"production",...}`.
2. **Readiness Probe (MongoDB + Indexes + Encryption Key)**:
   Open `https://<your-render-domain>/api/v1/health/ready` -> expect HTTP `200` with:
   ```json
   {
     "status": "ready",
     "environment": "production",
     "checks": {
       "database": "ok",
       "indexes_ready": true,
       "encryption_configured": true
     }
   }
   ```
3. **Authentication & Session Cookie Flow**:
   - Visit `https://<your-render-domain>/`.
   - If `BOOTSTRAP_OWNER_EMAIL` / `BOOTSTRAP_OWNER_PASSWORD` were configured, you will be redirected to `/login` — sign in with those credentials.
   - Otherwise you will be redirected to `/setup` — create your owner account (minimum 10-character password).
   - Confirm browser DevTools -> Application -> Cookies shows `tj_session` (`HttpOnly`, `Secure`, `SameSite=Lax`) on your single Render domain.

### 4. Verify Integrations Inside the App
1. **Settings -> Backend Readiness Checks**: Confirm `DATABASE PING: ok`, `INDEX BOOTSTRAP: true`, `ENCRYPTION KEY: true`.
2. **Settings -> FX Reference Rates**: Click **Sync Frankfurter** -> confirm ECB rates populate cleanly.
3. **Journal -> Trade Screenshot Upload**: Log a test manual trade (or use an existing one), upload a PNG/JPEG chart screenshot, reload the page to verify Cloudinary retrieval, then delete the test screenshot/trade.
4. **Settings -> Encrypted Backups**: Click **Download Encrypted Backup (.enc)**, then upload that `.json.gz.enc` file into **Verify .enc Archive Restore** to verify Fernet encryption and SHA-256 integrity.
5. **Settings -> AI Provider Settings**: Click **Test AI Connection** (if `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` is configured).
6. **Background Worker Logs**: Check Render **Logs** for `"Enqueued scheduled maintenance slot"` and `"Scheduled worker maintenance cycle complete"` after the `02:00 UTC` schedule (or right after initial startup if `WORKER_RUN_MISSED_ON_STARTUP=true`). Confirm subsequent restarts on the same day do **not** re-execute the same `schedule_key`.

---

## Troubleshooting Common Deployment Errors

| Symptom | Likely Cause | Fix |
|---|---|---|
| Container exits immediately with `STARTUP CONFIGURATION ERROR` | Missing or placeholder `MONGODB_URI`, `SESSION_SECRET` (<32 chars), `CREDENTIALS_ENCRYPTION_KEY`, or partial `CLOUDINARY_*`/`EXNESS_*`/`BOOTSTRAP_*` | Check exact variable spelling (`MONGODB_DB_NAME`, `CREDENTIALS_ENCRYPTION_KEY`) in Render Environment and verify formats against Section B & D. |
| `/api/v1/health/ready` returns `503` (`database: "error"`) | MongoDB Atlas Network Access blocking Render dynamic IP, or wrong `MONGODB_URI` password | Add Render Static Outbound IPs (or `0.0.0.0/0` alongside TLS + SCRAM auth) in Atlas Network Access, and verify user credentials. |
| `403 Origin not permitted` on login or mutations | `ALLOWED_ORIGINS` set to a stale/mismatched origin or custom domain not listed | Leave `ALLOWED_ORIGINS` blank to use `RENDER_EXTERNAL_URL` automatically, or set `ALLOWED_ORIGINS=https://your-custom-domain.com` (exact scheme + host, no trailing slash, no `*`). |
| `503 Cloudinary credentials ... are not configured` on screenshot upload | `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, or `CLOUDINARY_API_SECRET` missing | Add all three Cloudinary credentials in Render Environment and redeploy. |
| `502 API service is unreachable` briefly during boot | Next.js came up 1s before FastAPI finished binding `127.0.0.1:8000` | Transient only during boot; Render's `/api/v1/health` check waits for `200 OK` before routing traffic. If persistent, inspect `api` logs in Render. |
| Daily `02:00 UTC` job ran slightly late on Free plan | Render Free instances sleep after 15m idle | Upgrade to Render **Starter** for always-on exact-time cron, or keep `WORKER_RUN_MISSED_ON_STARTUP=true` for automatic single catch-up on wake. |
