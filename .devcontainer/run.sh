#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null; then
  python3 -m venv .devcontainer/.venv
  .devcontainer/.venv/bin/python -m pip install uv==0.13.9
  export PATH="$PWD/.devcontainer/.venv/bin:$PATH"
fi
# Run the checkout directly. Only install dependencies from the lockfile.
export UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=5 UV_LINK_MODE=copy
uv sync --locked --no-install-project --group ml
npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run build
# Leave the local origin and pairing checks intact. Do not start any sensors.
export APP_PROFILE=local APP_HOST=127.0.0.1 APP_PORT=8010
export STATE_DIR="$PWD/.venv/codespace-state"
export NETWORK_SENSOR_ENABLED=false FLOW_CAPTURE_ENABLED=false WINDOWS_INGEST_ENABLED=false
export WINDOWS_FLOWS_ENABLED=false VISION_ENABLED=false
export REMOTE_NOTIFICATIONS_ENABLED=false TELEMETRY_EXPORT_ENABLED=false
export PYTHONPATH="$PWD/src"
exec .venv/bin/python -c 'from sentinelfusion.cli import main; raise SystemExit(main(["serve"]))'
