#!/usr/bin/env bash
# Starts the backend and frontend together. Press Ctrl+C to stop both.
#   ./run.sh            open at http://localhost:5173 on this computer only
#   ./run.sh --network  also open at http://<this computer's IP>:5173 on the same Wi-Fi or LAN
set -e
cd "$(dirname "$0")"
FRONTEND_ARGS=()
if [ "${1:-}" = "--network" ]; then
  FRONTEND_ARGS=(-- --host)
fi
# The backend stays private to this computer; other devices reach it through the frontend.
( cd backend && ../.venv/bin/python -m flask run --host 127.0.0.1 ) &
BACKEND_PID=$!
trap 'kill $BACKEND_PID' EXIT
cd frontend && npm run dev "${FRONTEND_ARGS[@]}"
