# Open Search Pool

A free-first, provider-agnostic web search API. It combines pooled commercial provider keys with reusable metasearch software for no-key fallback.

## Core features

- Unified FastAPI endpoint: `POST /v1/search`.
- Multiple Tavily and Brave keys with database-coordinated rotation across workers, cooldowns and automatic failover.
- Request-level routing modes: `free_first`, `paid_first`, `free_only` and `paid_only`.
- Free fallback adapters: DDGS and optional operator-managed SearXNG.
- PostgreSQL is the durable source of truth for provider key state, developer API keys, daily usage and request logs.
- Redis provides TTL search caching, concurrent identical-request coalescing and atomic rolling-window per-minute rate limiting.
- Developer API keys are stored as SHA-256 hashes; raw keys are shown only once.
- Optional secured SQLAdmin dashboard.
- Docker Compose runs PostgreSQL 16, Redis 7 and the API with persistent data volumes and health checks.

> Free metasearch is not guaranteed unlimited. Upstream engines may rate-limit, block automated traffic, change availability or impose terms.

## Quick start

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD to a long random value.
# Set DATABASE_URL to use the same password.
# Add TAVILY_API_KEYS and/or BRAVE_API_KEYS if available.
docker compose up --build -d
```

Check readiness:

```bash
curl http://localhost:8000/health/live
curl http://localhost:8000/health/ready
curl http://localhost:8000/v1/providers
```

Open http://localhost:8000/docs for the interactive API reference. The Compose service waits for PostgreSQL and Redis health checks before starting.

## Search API

`POST /v1/search`

```json
{"query":"open source search engines","max_results":5,"strategy":"free_first"}
```

Optional fields: `provider` (`auto`, `tavily`, `brave`, `ddgs`, `searxng`), `strategy` (`free_first`, `paid_first`, `free_only`, `paid_only`), `search_depth` (`basic` or `advanced`), and `use_cache`.

When `provider=auto`, `free_first` (the default) tries DDGS and SearXNG before Tavily and Brave. `paid_first` reverses that order. `free_only` never calls paid providers; `paid_only` never calls free providers. An explicitly selected `provider` overrides the strategy. The service tries available keys for each paid provider before falling through to the next provider. A key is temporarily cooled down after quota, authentication or transient failures. Set `MAX_RETRIES_PER_PROVIDER=0` to try all available keys for that provider; a positive value caps the number of key attempts.

Redis caches successful search results for `CACHE_TTL_SECONDS`. Concurrent requests for the same normalized request briefly wait for the first request to populate the cache. If cache operations fail, live search continues without caching. Redis remains required for authenticated per-minute rate limiting; the service fails closed with HTTP 503 if the limiter is unavailable.

## Developer API keys and quotas

Set `ADMIN_API_TOKEN` and issue a key:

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

`GET /v1/usage` reports daily usage from PostgreSQL and current rolling-minute usage from Redis. Limits of zero mean unlimited. Every search request consumes quota, including cache hits and upstream failures. Daily quota checks and ledger writes are serialized with a PostgreSQL row lock. Per-minute limits use an atomic Redis Lua script.

## Health and operations

- `GET /health/live`: process liveness; does not depend on data services.
- `GET /health/ready`: readiness check for PostgreSQL and Redis.
- `GET /health`: compatibility health endpoint (same dependency checks as readiness).
- `GET /v1/providers`: provider availability and usage counters.

Redis is configured with a 256 MB memory cap and `noeviction` so rate-limit keys are not silently evicted under memory pressure. If Redis runs out of memory, cache writes are skipped and rate-limited requests fail closed rather than bypassing limits.

## Admin dashboard

The optional SQLAdmin dashboard is mounted at `/admin` only when `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `ADMIN_SECRET_KEY` are configured. In production, expose it only over HTTPS and restrict network access. Provider secrets and developer key hashes are not exposed as editable secrets.

## Configuration

See `.env.example`. Important settings:

- `DATABASE_URL`: PostgreSQL connection string.
- `REDIS_URL`: Redis connection string.
- `POSTGRES_PASSWORD`: Compose PostgreSQL password; use the same password in `DATABASE_URL`.
- `CACHE_TTL_SECONDS`: Redis search-cache lifetime; zero disables search caching.
- `REQUEST_LOG_RETENTION_DAYS`: retain provider request logs for this many days (default 30).
- `REQUIRE_API_KEY`: keep true on public deployments.

Keep `.env` private and never commit credentials. PostgreSQL and Redis data are persisted in named Docker volumes. Back up PostgreSQL; Redis is an operational cache/rate-limit store, not the durable usage ledger.

## Development

For local development outside Docker, start PostgreSQL and Redis and set host-reachable URLs, for example `DATABASE_URL=postgresql://search_pool:password@localhost:5432/search_pool` and `REDIS_URL=redis://localhost:6379/0`. Then:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
pytest
```

PostgreSQL integration tests are skipped unless `TEST_DATABASE_URL` points to a disposable test database. The API and auth integration tests truncate tables, so never point this variable at production data.

## License

MIT
