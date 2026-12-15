# Open Search Pool

A free-first, provider-agnostic search API that pools multiple API keys and automatically fails over when a key is exhausted, rate-limited, unhealthy, or temporarily unavailable.

## Features

- Unified FastAPI endpoint for web search.
- Multiple keys per provider with round-robin scheduling.
- Automatic failover on quota exhaustion, rate limits and transient provider errors.
- SQLite persistence for key state and request usage.
- Tavily and Brave Search adapters.
- In-memory TTL cache, health endpoint, provider status endpoint.
- Docker-ready; no paid dependency required to run the core service.

## Quick start

```bash
cp .env.example .env
# Add TAVILY_API_KEYS and/or BRAVE_API_KEYS to .env
docker compose up --build
```

Open http://localhost:8000/docs.

## Search API

`POST /v1/search`

```json
{"query":"open source search engines","max_results":5}
```

Optional request fields: `provider` (`auto`, `tavily`, `brave`), `search_depth` (`basic`, `advanced`), `freshness` (provider-dependent), and `use_cache`.

`GET /health` and `GET /v1/providers` expose service and pool status. Raw keys are never returned.

## Configuration

See `.env.example`. Keys are comma-separated. Keep `.env` private; never commit credentials.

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
