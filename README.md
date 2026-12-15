# Open Search Pool

A free-first, provider-agnostic search API. It combines API-key rotation for commercial providers with reusable metasearch software for no-key fallback.

## Features

- Unified FastAPI endpoint: `POST /v1/search`.
- Multiple API keys per provider with round-robin scheduling.
- Automatic failover across Tavily, Brave, DDGS and an optional SearXNG instance.
- **DDGS integration**: uses the maintained [ddgs](https://github.com/deedy5/ddgs) Python metasearch library; no API key required.
- **SearXNG integration**: connect your own [SearXNG](https://github.com/searxng/searxng) instance over its JSON search API.
- Provider-aware cooldowns, including `Retry-After` support for HTTP 429 responses.
- SQLite persistence for API-key fingerprints, key state and request usage. Raw provider keys are never stored.
- In-memory TTL cache, health endpoint and provider status endpoint.
- Optional secured management dashboard powered by SQLAdmin (provider-key state, developer keys and request logs).
- Developer API keys are stored as SHA-256 hashes; per-key daily quotas and per-minute rate limits are enforced in SQLite.
- Docker-ready; no paid dependency required to run the core service.

> Free metasearch is not a guaranteed unlimited service. Upstream engines may rate-limit, block automated traffic, change availability or impose their own terms. For reliable production workloads, operate your own SearXNG instance and/or configure API providers.

## Quick start

```bash
cp .env.example .env
# Add TAVILY_API_KEYS and/or BRAVE_API_KEYS if available.
# DDGS is enabled by default and can run without API keys.
docker compose up --build
```

Open http://localhost:8000/docs. By default, developer API authentication is required. Set `ADMIN_API_TOKEN` in `.env`, then issue your first client key using the admin endpoint below.

## Search API

`POST /v1/search`

```json
{"query":"open source search engines","max_results":5}
```

Optional request fields:

- `provider`: `auto` (default), `tavily`, `brave`, `ddgs`, `searxng`.
- `search_depth`: `basic` or `advanced` (currently used by Tavily).
- `use_cache`: enable or disable response caching.

In `auto` mode, the service tries configured providers in this order: Tavily, Brave, DDGS, then SearXNG. Missing API-key providers are skipped. DDGS is enabled by default.

## Developer API keys and quotas

Set a separate random `ADMIN_API_TOKEN` in `.env` to protect key-management endpoints. Generate it with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Create a client key (the raw key is returned only once):

```bash
curl -X POST http://localhost:8000/v1/admin/keys \\
  -H "X-Admin-Token: YOUR_ADMIN_API_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"name":"my-app","daily_limit":1000,"rate_limit_per_minute":60}'
```

Use the returned key on every search request:

```bash
curl -X POST http://localhost:8000/v1/search \\
  -H "Authorization: Bearer osp_YOUR_CLIENT_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"query":"open source AI frameworks"}'
```

Manage keys with `GET /v1/admin/keys` and revoke one with `DELETE /v1/admin/keys/{id}`, both using `X-Admin-Token`. Limits of `0` mean unlimited. Defaults are 1,000 requests per UTC day and 60 requests per minute. Every API request consumes quota, including cache hits and requests that fail at an upstream provider. Developers can inspect their own current usage with `GET /v1/usage` using their Bearer API key. Set `REQUIRE_API_KEY=false` only for trusted local development; do not disable it on a public deployment.

## SearXNG setup

Run your own SearXNG instance and enable JSON output in its `settings.yml`:

```yaml
search:
  formats:
    - html
    - json
```

Then set the base URL in `.env`:

```env
SEARXNG_BASE_URL=http://searxng:8080
```

The configured URL must be reachable from the Open Search Pool container. SearXNG's JSON format must be enabled or its API may return HTTP 403.

## Admin dashboard

The optional SQLAdmin dashboard is available at `/admin` only when all three settings are present: `ADMIN_USERNAME`, `ADMIN_PASSWORD` and `ADMIN_SECRET_KEY`. Use a strong unique password and a long random session secret. If any setting is empty, the admin UI is not mounted. The dashboard never displays or edits provider API secrets or developer key hashes; provider secrets remain in environment variables and client keys are only shown once at creation. It can enable/disable configured key fingerprints, adjust cooldowns, and inspect request logs. Generate a session secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. In production, expose the admin only over HTTPS and restrict network access where possible.

## Configuration

See `.env.example` for all settings. API keys are comma-separated. Keep `.env` private; never commit credentials.

## Development

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
pytest
```

## License

MIT
