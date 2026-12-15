#!/usr/bin/env bash
# Local stack: Docker Postgres/Redis + host API/dashboard.
# Usage: ./scripts/dev.sh [deps|api|dashboard|all]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
TARGET="${1:-all}"

dotenv() {
  local line
  line="$(grep -E "^[[:space:]]*${1}[[:space:]]*=" .env | head -n1 || true)"
  [[ -n "$line" ]] || { echo "Missing $1 in .env" >&2; exit 1; }
  echo "${line#*=}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}

start_deps() {
  echo "Starting Postgres and Redis..."
  docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres redis
  deadline=$((SECONDS + 120))
  while (( SECONDS < deadline )); do
    pg="$(docker inspect --format '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml -f docker-compose.dev.yml ps -q postgres)" 2>/dev/null || true)"
    rd="$(docker inspect --format '{{.State.Health.Status}}' "$(docker compose -f docker-compose.yml -f docker-compose.dev.yml ps -q redis)" 2>/dev/null || true)"
    if [[ "$pg" == "healthy" && "$rd" == "healthy" ]]; then
      echo "Postgres :5432 and Redis :6379 are ready."
      return
    fi
    sleep 2
  done
  echo "Deps may still be starting. Check: docker compose ps" >&2
}

start_api() {
  export DATABASE_URL="postgresql://$(dotenv POSTGRES_USER):$(dotenv POSTGRES_PASSWORD)@127.0.0.1:5432/$(dotenv POSTGRES_DB)"
  export REDIS_URL="redis://127.0.0.1:6379/0"
  export ENVIRONMENT=development
  [[ -d .venv ]] || python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  pip install -e ".[dev]" -q
  echo "API http://127.0.0.1:8000/docs"
  exec uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
}

start_dashboard() {
  cd "$ROOT/dashboard"
  export BACKEND_URL="http://127.0.0.1:8000"
  [[ -d node_modules ]] || npm install
  echo "Dashboard http://127.0.0.1:3000"
  exec npm run dev
}

case "$TARGET" in
  deps) start_deps ;;
  api) start_api ;;
  dashboard) start_dashboard ;;
  all)
    start_deps
    echo "Starting API and dashboard (Ctrl+C stops both; Docker deps keep running)..."
    "$0" api &
    API_PID=$!
    "$0" dashboard &
    DASH_PID=$!
    trap 'kill "$API_PID" "$DASH_PID" 2>/dev/null || true' EXIT INT TERM
    echo "API http://127.0.0.1:8000/docs"
    echo "Dashboard http://127.0.0.1:3000"
    wait
    ;;
  *)
    echo "Usage: $0 [all|deps|api|dashboard]" >&2
    exit 1
    ;;
esac
