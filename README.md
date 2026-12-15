# Open Search Pool

A free-first, provider-agnostic web search API with pooled provider credentials, automatic failover, PostgreSQL persistence and Redis caching.

## Features

- Unified FastAPI endpoint: `POST /v1/search`.
- Multiple Tavily and Brave keys, stored encrypted in PostgreSQL and rotated across workers.
- Standalone Next.js admin dashboard: overview, provider management, online request testing, analytics and request logs.
- Provider keys can be added, enabled, disabled and deleted in the dashboard; raw keys are never shown again.
- Routing strategies: `free_first`, `paid_first`, `free_only`, `paid_only`.
- Free fallback adapters: DDGS and optional SearXNG.
- PostgreSQL stores provider credentials, developer API keys, usage and request logs.
- Redis provides TTL search caching, request coalescing and atomic rolling-window rate limiting.
- Docker Compose runs PostgreSQL 16, Redis 7, the FastAPI service and the Next.js dashboard with persistent volumes.

> Free metasearch is not guaranteed unlimited. Upstream engines may rate-limit, block automated traffic, change availability or impose terms.

## Quick start

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD and DATABASE_URL to matching strong credentials.
# Set ADMIN_USERNAME, ADMIN_PASSWORD and ADMIN_SECRET_KEY.
docker compose up --build -d
```

Open the Next.js admin console at http://localhost:3000/. Sign in with the admin credentials, then open **Provider & Keys** to add Tavily or Brave API keys. The API is at http://localhost:8000/v1/search, and Swagger docs are at http://localhost:8000/docs. Dashboard `/backend/*` rewrites go to FastAPI via `BACKEND_URL` (Compose sets `http://open-search-pool:8000`). Keys are encrypted before being written to PostgreSQL. The same `ADMIN_SECRET_KEY` must be retained for the lifetime of the stored keys; changing it makes existing provider credentials undecryptable.

Check readiness:

```bash
curl http://localhost:8000/health/live
curl http://localhost:8000/health/ready
curl http://localhost:8000/v1/providers
```

The interactive API reference is at http://localhost:8000/docs.

## Search API

`POST /v1/search`

```json
{"query":"open source search engines","max_results":5,"strategy":"free_first"}
```

Optional fields: `provider` (`auto`, `tavily`, `brave`, `ddgs`, `searxng`), `strategy` (`free_first`, `paid_first`, `free_only`, `paid_only`), `search_depth` (`basic` or `advanced`), and `use_cache`.

When `provider=auto`, `free_first` tries DDGS and SearXNG before Tavily and Brave. `paid_first` reverses that order. `free_only` never calls paid providers; `paid_only` never calls free providers. An explicitly selected provider overrides the strategy. The service tries available keys for each paid provider before falling through to the next provider. Keys are cooled down after quota, authentication or transient failures.

Redis caches successful search results for `CACHE_TTL_SECONDS`. Redis remains required for authenticated per-minute rate limiting; the service fails closed with HTTP 503 if the limiter is unavailable.

## Developer API keys and quotas

Set `ADMIN_API_TOKEN` and issue a developer key:

```bash
curl -X POST http://localhost:8000/v1/admin/keys \
  -H "X-Admin-Token: YOUR_ADMIN_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"my-app","daily_limit":1000,"rate_limit_per_minute":60}'
```

Use the returned key:

```bash
curl -X POST http://localhost:8000/v1/search \
  -H "Authorization: Bearer osp_YOUR_CLIENT_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"open source AI frameworks"}'
```

`GET /v1/usage` reports daily usage from PostgreSQL and current rolling-minute usage from Redis. Limits of zero mean unlimited.

## Admin dashboard

The dashboard includes:
- **Overview:** request volume, success rate, average latency, ready key count, request trends and provider distribution.
- **Request testing:** send a search request from the browser and inspect the JSON response, selected provider and latency.
- **Provider keys:** add, enable, disable and delete Tavily/Brave credentials.
- **Reports:** request/error trends, provider success rates and error type distribution.
- **Request logs:** filter by provider and status. Raw search queries are not stored; logs contain SHA-256 query hashes.

The Next.js dashboard owns `/`. Its `/backend/*` rewrites proxy to FastAPI for session login/logout and authenticated dashboard APIs; the legacy embedded HTML dashboard has been removed.

The admin console is available only when `ADMIN_USERNAME`, `ADMIN_PASSWORD` and `ADMIN_SECRET_KEY` are configured. In production, expose it only over HTTPS and restrict network access.

## Configuration

See `.env.example`. Provider API keys are no longer configured in environment variables; add them in the dashboard.

Important settings:
- `DATABASE_URL`: PostgreSQL connection string.
- `REDIS_URL`: Redis connection string.
- `POSTGRES_PASSWORD`: Compose PostgreSQL password; use the same password in `DATABASE_URL`.
- `ADMIN_SECRET_KEY`: stable secret used for dashboard sessions and provider-key encryption. Back it up securely and do not rotate it without re-encrypting stored keys.
- `CACHE_TTL_SECONDS`: Redis search-cache lifetime; zero disables search caching.
- `REQUEST_LOG_RETENTION_DAYS`: request-log retention (default 30).
- `REQUIRE_API_KEY`: keep true on public deployments.

Keep `.env` private. PostgreSQL and Redis data are persisted in named Docker volumes. Back up PostgreSQL; Redis is an operational cache/rate-limit store, not the durable usage ledger.

## Development

For day-to-day work, only Postgres and Redis run in Docker. FastAPI and the Next.js dashboard run on the host with hot reload. Start each process in its own terminal.

| Process | URL |
|---------|-----|
| Dashboard | http://127.0.0.1:3000 |
| API / docs | http://127.0.0.1:8000/docs |
| Postgres | `127.0.0.1:5433` (host; container still uses 5432) |
| Redis | `127.0.0.1:6380` (host; container still uses 6379) |

Host ports `5433` / `6380` avoid clashing with other local stacks that already use `5432` / `6379`. Keep Compose service hostnames (`postgres` / `redis`) in `.env` for full-stack Docker; override URLs only when running the API on the host.

### 1. Postgres and Redis

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres redis
```

### 2. FastAPI (host)

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# macOS / Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

Point the API at the published host ports. Replace `USER`, `PASSWORD`, and `DB` with `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` from `.env`:

```powershell
# Windows (PowerShell)
$env:DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5433/DB"
$env:REDIS_URL = "redis://127.0.0.1:6380/0"
$env:ENVIRONMENT = "development"
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

```bash
# macOS / Linux
export DATABASE_URL="postgresql://USER:PASSWORD@127.0.0.1:5433/DB"
export REDIS_URL="redis://127.0.0.1:6380/0"
export ENVIRONMENT=development
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 3. Next.js dashboard (host)

```bash
cd dashboard
npm install   # first time only
# Windows (PowerShell):
$env:BACKEND_URL = "http://127.0.0.1:8000"
# macOS / Linux: export BACKEND_URL=http://127.0.0.1:8000
npm run dev
```

`BACKEND_URL` makes dashboard `/backend/*` rewrites hit local FastAPI.

### 4. Tests

```bash
pytest
```

PostgreSQL integration tests are skipped unless `TEST_DATABASE_URL` points to a disposable test database. Never point it at production data.

### Full stack (Docker)

Use `docker compose up --build -d` to run API (`:8000`), dashboard (`:3000`), Postgres and Redis together.

## Project structure

```
app/                 FastAPI service
dashboard/           Next.js admin console
migrations/          Alembic migrations
tests/               Pytest suite
docker-compose.yml   Full stack
docker-compose.dev.yml  Host-published Postgres/Redis ports
```

## License

MIT
