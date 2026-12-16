#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd -- "$root"
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
    printf '%s\n' 'Usage: bash scripts/run-local.sh [sentinelfusion command and arguments]' 'Default command: serve'
    exit 0
fi
bin="$(bash scripts/setup-wsl.sh --print-env)/bin/sentinelfusion"
if [[ ! -x "$bin" ]]; then
    printf '%s\n' 'Set up this checkout by running the following command:' 'bash scripts/setup-wsl.sh' >&2
    exit 1
fi
if (( $# == 0 )); then
    set -- serve
fi
exec "$bin" "$@"
