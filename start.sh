#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "Missing .env. Copy .env.example to .env and configure your Supabase project first." >&2
  exit 1
fi

require_env_value() {
  local key="$1"
  if ! grep -Eq "^[[:space:]]*${key}[[:space:]]*=[[:space:]]*[^[:space:]#]" .env; then
    echo "Set ${key} in .env before starting GammaHive." >&2
    exit 1
  fi
}

require_env_value "NEXT_PUBLIC_SUPABASE_URL"
if ! grep -Eq '^[[:space:]]*NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY[[:space:]]*=[[:space:]]*[^[:space:]#]' .env &&
   ! grep -Eq '^[[:space:]]*NEXT_PUBLIC_SUPABASE_ANON_KEY[[:space:]]*=[[:space:]]*[^[:space:]#]' .env; then
  echo "Set NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY (or the legacy NEXT_PUBLIC_SUPABASE_ANON_KEY) in .env." >&2
  exit 1
fi
require_env_value "SUPABASE_URL"

DATABASE_PROVIDER="$(sed -nE 's/^[[:space:]]*DATABASE_PROVIDER[[:space:]]*=[[:space:]]*"?([^"#[:space:]]*).*/\1/p' .env | tail -n1 | tr '[:upper:]' '[:lower:]')"
DATABASE_PROVIDER="${DATABASE_PROVIDER:-supabase}"
if [[ "$DATABASE_PROVIDER" == "supabase" ]]; then
  require_env_value "DATABASE_URL"
elif [[ "$DATABASE_PROVIDER" == "supabase_https" ]]; then
  require_env_value "SUPABASE_SECRET_KEY"
else
  require_env_value "LOCAL_DATABASE_URL"
fi

for command in node curl; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "$command is required and must be available on PATH." >&2
    exit 1
  fi
done

node -e '
const net = require("node:net");
if (Number(process.versions.node.split(".")[0]) < 20) {
  console.error("Node.js 20 or newer is required.");
  process.exit(1);
}
const ports = [8000, 3000];
function check(index) {
  if (index === ports.length) return;
  const port = ports[index];
  const server = net.createServer();
  server.once("error", () => {
    console.error(`Port ${port} is unavailable. Stop the process using it and retry.`);
    process.exitCode = 1;
  });
  server.listen(port, "127.0.0.1", () => server.close(() => check(index + 1)));
}
check(0);
'

VENV_DIR="$ROOT_DIR/backend/.venv-research"
if [[ -f "$VENV_DIR/Scripts/python.exe" ]]; then
  PYTHON="$VENV_DIR/Scripts/python.exe"
elif [[ -f "$VENV_DIR/bin/python" ]]; then
  PYTHON="$VENV_DIR/bin/python"
else
  PYTHON_BOOTSTRAP=()
  if command -v py >/dev/null 2>&1 &&
     py -3.12 -c 'import sys; sys.exit(not ((3, 12) <= sys.version_info[:2] < (3, 15)))' >/dev/null 2>&1; then
    PYTHON_BOOTSTRAP=(py -3.12)
  fi
  for candidate in python3.12 python3 python; do
    if [[ ${#PYTHON_BOOTSTRAP[@]} -gt 0 ]]; then break; fi
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(not ((3, 12) <= sys.version_info[:2] < (3, 15)))' >/dev/null 2>&1; then
      PYTHON_BOOTSTRAP=("$candidate")
      break
    fi
  done
  if [[ ${#PYTHON_BOOTSTRAP[@]} -eq 0 ]]; then
    echo "Python 3.12 to 3.14 is required to create the backend research environment." >&2
    exit 1
  fi
  echo "Creating separate backend research virtual environment..."
  "${PYTHON_BOOTSTRAP[@]}" -m venv "$VENV_DIR"
  if [[ -f "$VENV_DIR/Scripts/python.exe" ]]; then
    PYTHON="$VENV_DIR/Scripts/python.exe"
  elif [[ -f "$VENV_DIR/bin/python" ]]; then
    PYTHON="$VENV_DIR/bin/python"
  else
    echo "The backend virtual environment was created without a Python executable." >&2
    exit 1
  fi
fi

if ! "$PYTHON" -c 'import sys; sys.exit(not ((3, 12) <= sys.version_info[:2] < (3, 15)))'; then
  echo "The backend research environment must use Python 3.12 to 3.14." >&2
  exit 1
fi

if ! "$PYTHON" -c 'import alembic, defusedxml, fastapi, google.genai, httpx, jwt, openpyxl, pydantic_settings, psycopg, sqlalchemy, uvicorn, vectorbt; from packaging.version import Version; assert Version("1.2.3") <= Version(vectorbt.__version__) < Version("1.3")' >/dev/null 2>&1; then
  echo "Installing missing backend dependencies..."
  "$PYTHON" -m pip install -r "$ROOT_DIR/backend/requirements.txt"
fi

if [[ ! -f frontend/node_modules/next/dist/bin/next ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "npm is required to install frontend dependencies." >&2
    exit 1
  fi
  echo "Installing frontend dependencies..."
  (cd frontend && npm ci)
fi

if [[ "$DATABASE_PROVIDER" != "supabase" && "$DATABASE_PROVIDER" != "supabase_https" ]]; then
  PG_HOME="${LOCAL_POSTGRES_HOME:-${LOCALAPPDATA:-}/GammaHive/postgres17}"
  PG_DATA="${LOCAL_POSTGRES_DATA:-${LOCALAPPDATA:-}/GammaHive/pgdata17}"
  if [[ -x "$PG_HOME/bin/pg_ctl.exe" || -x "$PG_HOME/bin/pg_ctl" ]] &&
     ! "$PYTHON" -c "import socket; socket.create_connection(('127.0.0.1', 5432), 1)" >/dev/null 2>&1; then
    echo "Starting local PostgreSQL..."
    "$PG_HOME/bin/pg_ctl" -D "$PG_DATA" -l "$PG_DATA/server.log" \
      -o "-c listen_addresses=127.0.0.1 -p 5432" -w -t 60 start >/dev/null 2>&1 || true
  fi
fi

if [[ "$DATABASE_PROVIDER" == "supabase_https" ]]; then
  echo "Checking Supabase HTTPS database setup..."
  if ! (cd backend && "$PYTHON" -c '
from app.database.supabase_http import get_supabase_http
try:
    ready = get_supabase_http().request("POST", "gammahive_https_ready", rpc=True, payload={})
    if ready is not True:
        raise RuntimeError("The required service-role grants are missing.")
except RuntimeError as error:
    print(f"Supabase HTTPS setup is unavailable: {error}")
    raise SystemExit(1)
'); then
    echo "Apply the Supabase HTTPS functions and grants described in README.md before starting." >&2
    exit 1
  fi
elif [[ "${SKIP_MIGRATIONS:-0}" == "1" ]]; then
  echo "SKIP_MIGRATIONS=1: skipping database migrations."
else
  echo "Applying database migrations (DATABASE_PROVIDER=$DATABASE_PROVIDER)..."
  if ! (cd backend && "$PYTHON" -m alembic upgrade head); then
    echo "Migration failed. For Supabase with port 5432 blocked, run backend/alembic/manual/*.sql" >&2
    echo "in the Supabase SQL Editor, then start with: SKIP_MIGRATIONS=1 bash start.sh" >&2
    echo "Or set DATABASE_PROVIDER=local in .env to use a local PostgreSQL." >&2
    exit 1
  fi
fi

backend_pid=""
frontend_pid=""
cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; fi
  if [[ -n "$frontend_pid" ]]; then kill "$frontend_pid" 2>/dev/null || true; fi
  if [[ -n "$backend_pid" ]]; then wait "$backend_pid" 2>/dev/null || true; fi
  if [[ -n "$frontend_pid" ]]; then wait "$frontend_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "Starting backend and frontend..."
(cd backend && exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000) &
backend_pid=$!
wait_attempts=60
if [[ "${FRONTEND_MODE:-dev}" == "prod" ]]; then
  wait_attempts=300
  # Fastest page changes: compile once, then serve the optimised build.
  (cd frontend && node node_modules/next/dist/bin/next build && exec node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000) &
else
  # Turbopack compiles pages far faster than webpack in dev, avoiding slow first loads and chunk timeouts.
  (cd frontend && exec node node_modules/next/dist/bin/next dev --turbopack --hostname 127.0.0.1 --port 3000) &
fi
frontend_pid=$!

wait_for_http() {
  local name="$1" url="$2" attempt status
  for ((attempt = 1; attempt <= wait_attempts; attempt++)); do
    if ! kill -0 "$backend_pid" 2>/dev/null || ! kill -0 "$frontend_pid" 2>/dev/null; then
      echo "A GammaHive process exited before startup completed. Check the output above." >&2
      return 1
    fi
    status="$(curl --noproxy '*' --silent --max-time 2 --output /dev/null --write-out '%{http_code}' "$url" || true)"
    if [[ "$status" =~ ^[23][0-9][0-9]$ ]]; then
      echo "$name is ready."
      return 0
    fi
    sleep 2
  done
  echo "$name did not become ready at $url. Check the output above." >&2
  return 1
}

wait_for_http "Backend API" "http://127.0.0.1:8000/healthz"
wait_for_http "Frontend" "http://127.0.0.1:3000/login"

echo
echo "GammaHive is running:"
echo "  Dashboard: http://localhost:3000"
echo "  API docs:  http://localhost:8000/docs"
echo "  Press Ctrl+C to stop both processes."

while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 1
done
echo "A GammaHive process exited. Stopping the remaining process." >&2
exit 1
