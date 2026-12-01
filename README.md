# Trading Journal

Personal, multi-asset trading journal with evidence-grounded AI reviews, broker synchronization, deterministic risk analytics, and psychology coaching.

See [trading_project_blueprint.pdf](./trading_project_blueprint.pdf) for the complete architecture and roadmap.

## Current Phase: Phase 0 — Project Foundation

Phase 0 establishes:
- Monorepo structure (`apps/web` Next.js App Router + `apps/api` FastAPI)
- Environment-separated configuration (`development` / `staging` / `production`) with secret redaction
- MongoDB connection + idempotent index bootstrapping across user-scoped collections
- Argon2id owner setup & session-cookie authentication (proxied same-origin via Next.js)
- Immutable audit logging (`audit_logs`) for auth and preference updates
- Health and readiness endpoints (`/api/v1/health`, `/api/v1/health/ready`)
- Local dev infrastructure (`docker-compose.yml`), Render blueprint (`render.yaml`), and GitHub Actions CI

## Local Development

### 1. Environment Setup

Copy `.env.example` to `.env` (and optionally `apps/api/.env`, `apps/web/.env.local`) and fill in local values:

```bash
cp .env.example .env
```

### 2. Start Local MongoDB & MinIO (Optional for full DB persistence)

```bash
docker compose up -d
```

### 3. Run FastAPI Backend (`apps/api`)

```bash
cd apps/api
uv sync --dev
uv run uvicorn app.main:app --reload --port 8000
```

### 4. Run Next.js Frontend (`apps/web`)

```bash
cd apps/web
npm install
npm run dev
```

Visit `http://localhost:3000`. When the database has no users yet, `/setup` guides first-owner creation; afterward `/login` handles authentication.

## Running Tests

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
