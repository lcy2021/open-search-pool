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

Open the Next.js admin console at http://localhost:3622/. Sign in with the admin credentials, then open **Provider & Keys** to add Tavily or Brave API keys. The API is available through the same gateway at http://localhost:3622/v1/search, and Swagger docs are at http://localhost:3622/docs. Only port 3622 is published on the host; Nginx routes dashboard traffic to Next.js and API/health/docs traffic to FastAPI over the private Docker network. Keys are encrypted before being written to PostgreSQL. The same `ADMIN_SECRET_KEY` must be retained for the lifetime of the stored keys; changing it makes existing provider credentials undecryptable.

Check readiness:

```bash
curl http://localhost:3622/health/live
curl http://localhost:3622/health/ready
curl http://localhost:3622/v1/providers
```

The interactive API reference is at http://localhost:3622/docs.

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
curl -X POST http://localhost:3622/v1/admin/keys \
  -H "X-Admin-Token: YOUR_ADMIN_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"my-app","daily_limit":1000,"rate_limit_per_minute":60}'
```

Use the returned key:

```bash
curl -X POST http://localhost:3622/v1/search \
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

The Next.js dashboard owns `/`. Nginx forwards its internal `/backend/*` requests to FastAPI for session login/logout and authenticated dashboard APIs; the legacy embedded HTML dashboard has been removed.\n\nThe admin console is available only when `ADMIN_USERNAME`, `ADMIN_PASSWORD` and `ADMIN_SECRET_KEY` are configured. In production, expose it only over HTTPS and restrict network access.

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

For day-to-day work, only Postgres and Redis run in Docker. FastAPI and the Next.js dashboard run on the host with hot reload.

**Windows (PowerShell):** `.\scripts\dev.ps1` — or `deps` / `api` / `dashboard` as the first argument.

**macOS / Linux:** `./scripts/dev.sh` — same arguments.

| Process | URL |
|---------|-----|
| Dashboard | http://127.0.0.1:3000 |
| API / docs | http://127.0.0.1:8000/docs |
| Postgres | `127.0.0.1:5432` |
| Redis | `127.0.0.1:6379` |

The API scripts override `DATABASE_URL` / `REDIS_URL` to `127.0.0.1` so you can keep the Compose host names (`postgres` / `redis`) in `.env` for full-stack Docker. The dashboard uses `BACKEND_URL=http://127.0.0.1:8000` so `/backend/*` rewrites hit local FastAPI.

Manual equivalent:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres redis
python -m venv .venv && source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
# set DATABASE_URL and REDIS_URL to 127.0.0.1, then:
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
cd dashboard && BACKEND_URL=http://127.0.0.1:8000 npm run dev
pytest
```

Use full `docker compose up --build -d` when you need the Nginx gateway and production-like layout on port 3622.

PostgreSQL integration tests are skipped unless `TEST_DATABASE_URL` points to a disposable test database. Never point it at production data.

## License

MIT
