#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

log=.devcontainer/demo/startup.log
health=http://127.0.0.1:8010/api/v1/health

if curl -fsS --max-time 3 "$health" >/dev/null 2>&1; then
  echo "Already running at $health"
  exit 0
fi

# Keep the server alive when the startup hook exits. The launcher does not need GitHub tokens.
: >"$log"
nohup setsid env -u GITHUB_TOKEN -u GH_TOKEN bash .devcontainer/run.sh >>"$log" 2>&1 </dev/null &
server=$!
echo "Starting the demo. See $log for progress."
for attempt in {1..900}; do
  if ! kill -0 "$server" 2>/dev/null; then
    echo "Startup failed. See $log in the workspace." >&2
    exit 1
  fi
  if curl -fsS --max-time 3 "$health" >/dev/null 2>&1; then
    echo "Ready at $health" | tee -a "$log"
    exit 0
  fi
  sleep 1
done
echo "No response after 15 minutes. See $log in the workspace." >&2
exit 1
