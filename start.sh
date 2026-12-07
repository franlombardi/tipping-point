#!/bin/sh
# Tipping Point for macOS and Linux: run  ./start.sh  in a terminal.
# The first time, it sets everything up. After that, it just starts the app.
# To stop the app, press Ctrl+C in this terminal.
set -e
cd "$(dirname "$0")"

fail() {
  printf '\n  %s\n\n' "$1"
  exit 1
}

# --- 1. The two tools it needs ------------------------------------------------
command -v uv >/dev/null 2>&1 ||
  fail "uv is not installed. It runs the Python backend. Install it with:  curl -LsSf https://astral.sh/uv/install.sh | sh  (or see https://docs.astral.sh/uv/), then run ./start.sh again."
command -v npm >/dev/null 2>&1 ||
  fail "Node.js is not installed. It runs the website. Install the LTS version from https://nodejs.org, then run ./start.sh again."

# --- 2. Your API key ----------------------------------------------------------
if [ ! -f backend/.env ]; then
  cp backend/.env.example backend/.env
  printf '\n  First-time setup: Tipping Point needs your own Anthropic API key.\n'
  printf '  Get one at https://console.anthropic.com (Settings, API keys).\n\n'
  printf '  Open backend/.env in any text editor, paste your key right after\n'
  printf '  ANTHROPIC_API_KEY= with no spaces, and save.\n\n'
  printf '  Press Enter here when you have saved it. '
  read -r _
fi
grep -Eq '^ANTHROPIC_API_KEY=.+' backend/.env ||
  fail "No Anthropic API key found in backend/.env. Paste your key after ANTHROPIC_API_KEY= , save, and run ./start.sh again."

# --- 3. One-time installs -----------------------------------------------------
if [ ! -d frontend/node_modules ]; then
  printf "\n  Installing the website's packages. This takes a minute, only the first time...\n"
  (cd frontend && npm ci)
fi
(cd backend && uv sync --quiet)

# --- 4. Start both parts, then open the app -----------------------------------
up() { curl -s -o /dev/null "$1"; }
pids=""
kill_parts() { if [ -n "$pids" ]; then kill $pids 2>/dev/null || true; fi; }
stop() {
  kill_parts
  exit 0
}
trap stop INT TERM

if ! up http://localhost:8000/health; then
  (cd backend && exec uv run uvicorn app.main:app --port 8000) &
  pids="$pids $!"
fi
if ! up http://localhost:3000; then
  (cd frontend && exec npm run dev) &
  pids="$pids $!"
fi

printf '\n  Starting Tipping Point. The app opens in your browser when it is ready...\n'
tries=0
until up http://localhost:3000; do
  tries=$((tries + 1))
  [ "$tries" -ge 90 ] && { kill_parts; fail "The website did not start within 3 minutes. Look above for an error."; }
  sleep 2
done

url=http://localhost:3000
if command -v open >/dev/null 2>&1; then open "$url"
elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1
else printf '  Open %s in your browser.\n' "$url"
fi
printf '\n  Tipping Point is running at %s. Press Ctrl+C to stop it.\n\n' "$url"
wait
