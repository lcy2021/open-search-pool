# Open Search Pool

A free-first, provider-agnostic search API. It combines API-key rotation for commercial providers with reusable metasearch software for no-key fallback.

## Features

- Unified FastAPI endpoint: `POST /v1/search`.
- Multiple API keys per provider with round-robin scheduling and automatic failover across Tavily, Brave, DDGS and optional SearXNG.
- PostgreSQL is the durable source of truth for provider keys, developer API keys, quotas, usage records and request logs.
- Redis provides expiring search-result caching and atomic rolling-window per-minute rate limiting.
- Developer API keys are stored as SHA-256 hashes; raw client keys are shown only once.
- Optional secured SQLAdmin dashboard.
- Docker Compose includes PostgreSQL 16 and Redis 7 with persistent volumes and health checks.

> Free metasearch is not guaranteed unlimited. Upstream engines may rate-limit, block automated traffic, change availability or impose terms.

## Quick start

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD to a long random value.
# Set DATABASE_URL to use the same password.
# Add TAVILY_API_KEYS and/or BRAVE_API_KEYS if available.
docker compose up --build -d
```

Open http://localhost:8000/docs. The service waits for PostgreSQL and Redis health checks before starting. Both services use persistent Docker volumes.

## Search API

`POST /v1/search`

```json
{"query":"open source search engines","max_results":5}
```

Optional fields: `provider` (`auto`, `tavily`, `brave`, `ddgs`, `searxng`), `search_depth` (`basic` or `advanced`), and `use_cache`.

In auto mode the service tries Tavily, Brave, DDGS, then SearXNG. Cache entries are stored in Redis with `CACHE_TTL_SECONDS` expiry.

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

`GET /v1/usage` reports daily usage from PostgreSQL and current rolling-minute usage from Redis. Limits of zero mean unlimited. Every request consumes quota, including cache hits and upstream failures. Daily quota enforcement and usage ledger writes are protected by PostgreSQL row-level transactions; the per-minute limiter uses an atomic Redis Lua script. Redis must be available for authenticated search requests.

## Admin dashboard

The optional SQLAdmin dashboard is mounted at `/admin` only when `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `ADMIN_SECRET_KEY` are configured. In production, expose it only over HTTPS and restrict network access. Provider secrets and developer key hashes are not exposed as editable secrets.

## Configuration

See `.env.example`. Important settings:

- `DATABASE_URL`: PostgreSQL connection string.
- `REDIS_URL`: Redis connection string.
- `POSTGRES_PASSWORD`: Compose PostgreSQL password; use the same password in `DATABASE_URL`.
- `CACHE_TTL_SECONDS`: Redis search-cache lifetime.
- `REQUIRE_API_KEY`: keep true on public deployments.

Keep `.env` private and never commit credentials. PostgreSQL and Redis data are persisted in named Docker volumes. Back up PostgreSQL; Redis is an operational cache/rate-limit store, not the billing source of truth.

## Development

For local development outside Docker, start PostgreSQL and Redis and set host-reachable URLs, for example `DATABASE_URL=postgresql://search_pool:password@localhost:5432/search_pool` and `REDIS_URL=redis://localhost:6379/0`. Then:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
pytest
```

## License

MIT
