#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
unit=sentinelfusion-dashboard.service
health=http://127.0.0.1:8000/api/v1/health
if ! systemctl --user is-active --quiet "$unit"; then
    if curl --noproxy '*' --silent --max-time 2 --output /dev/null "$health"; then
        echo 'Port 8000 is already in use. Check the running dashboard before starting another.'
        exit 1
    fi
    if [[ ! -S ${WSL_INTEROP:-} ]]; then
        echo 'Windows access is unavailable. Open this launcher from Windows using Ubuntu WSL.'
        exit 1
    fi
    systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
        --setenv=WSL_INTEROP="$WSL_INTEROP" --setenv=PATH="$PATH" \
        /bin/bash "$PWD/scripts/run-local.sh" live --windows-interface Wi-Fi --windows-flows
fi

for attempt in {1..60}; do
    if systemctl --user is-active --quiet "$unit" &&
        curl --noproxy '*' --silent --fail --max-time 2 "$health" | grep -q '"status":"ok"'; then
        echo 'SentinelFusion is running at http://localhost:8000/'
        echo 'If Chrome asks, copy this one-time pairing code within 10 minutes.'
        bash scripts/run-local.sh pair
        exit 0
    fi
    if ! systemctl --user is-active --quiet "$unit"; then break; fi
    sleep 1
done
echo 'Dashboard startup failed. In Ubuntu, check systemctl --user status sentinelfusion-dashboard.service.'
exit 1
