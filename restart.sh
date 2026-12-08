#!/usr/bin/env bash
# Rebuild and restart RSI Foundry (Docker by default, or --local without Docker).
set -euo pipefail

cd "$(dirname "$0")"

PORT="${RSI_PORT:-8420}"
MODE="${1:-docker}"

if [[ "${MODE}" == "--local" ]]; then
  echo "[restart.sh] Building frontend UI..."
  (cd frontend && npm run build)

  echo "[restart.sh] Running test suite..."
  python3 -m pytest -v

  echo "[restart.sh] Starting RSI Foundry locally on http://127.0.0.1:${PORT} ..."
  exec env PYTHONPATH=src RSI_HOST=127.0.0.1 RSI_PORT="${PORT}" python3 -m rsi_demo.foundry_server
fi

echo "[restart.sh] Stopping any running RSI Foundry containers..."
docker compose down --remove-orphans

echo "[restart.sh] Building RSI Foundry Docker image..."
docker compose build

echo "[restart.sh] Starting RSI Foundry container on port ${PORT}..."
docker compose up -d

echo "[restart.sh] Waiting for RSI Foundry health check..."
for i in $(seq 1 30); do
  if curl --noproxy '*' -sf "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "[restart.sh] RSI Foundry is live at http://127.0.0.1:${PORT}"
    echo "[restart.sh] View logs: docker compose logs -f"
    echo "[restart.sh] Stop:      docker compose down"
    exit 0
  fi
  sleep 1
done

echo "[restart.sh] Timed out waiting for http://127.0.0.1:${PORT}/api/health"
docker compose logs --tail=50
exit 1
