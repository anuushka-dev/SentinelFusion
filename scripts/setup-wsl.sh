#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf '%s\n' \
        'Usage: bash scripts/setup-wsl.sh [--system-python | --check | --print-env | --print-uv | --help]' \
        'Set up the locked SentinelFusion foundation for the current Linux user.' \
        'Use --system-python to use the distro Python 3.14 or 3.15.' \
        'Use --check to verify an existing environment offline.'
}

if (( $# > 1 )); then
    usage >&2
    exit 2
fi

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/sentinelfusion"
workspace_key="$(printf '%s' "$project_dir" | sha256sum | cut -c1-16)"
project_environment="$cache_dir/environments/$workspace_key"
uv_version=0.13.13
uv_path="$cache_dir/tools/uv-$uv_version"

case "${1:-}" in
    --help|-h) usage; exit 0 ;;
    --print-env) printf '%s\n' "$project_environment"; exit 0 ;;
    --print-uv) printf '%s\n' "$uv_path"; exit 0 ;;
    --check|--system-python|"") ;;
    *) usage >&2; exit 2 ;;
esac

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    printf '%s\n' 'This setup targets Ubuntu WSL2 or another x86-64 Linux environment.' >&2
    exit 2
fi

export UV_PROJECT_ENVIRONMENT="$project_environment"
cd -- "$project_dir"

if [[ "${1:-}" == --check ]]; then
    if [[ ! -x "$uv_path" || ! -x "$project_environment/bin/sentinelfusion" ]]; then
        printf '%s\n' 'The foundation environment is missing. Run setup without --check.' >&2
        exit 1
    fi
    "$uv_path" sync --locked --offline --check --inexact --python "$project_environment/bin/python"
    "$project_environment/bin/sentinelfusion" doctor --json
    exit
fi

if [[ ! -f uv.lock ]]; then
    printf '%s\n' 'Missing uv.lock. Set up the workspace from a complete source copy.' >&2
    exit 2
fi

if [[ ! -x "$uv_path" ]]; then
    mkdir -p -- "$(dirname -- "$uv_path")"
    stage="$(mktemp -d)"
    trap 'rm -f -- "$stage/uv.tgz" "$stage/uv"; rmdir -- "$stage"' EXIT
    archive=uv-x86_64-unknown-linux-gnu
    release="https://github.com/astral-sh/uv/releases/download/$uv_version"
    checksum=f5721ccf97321af0b405ca7d615a830a332848e3dfb293bcd93e95c829ab37a9
    curl --proto '=https' --retry 2 --max-time 180 -fsSL \
        "$release/$archive.tar.gz" -o "$stage/uv.tgz"
    printf '%s  %s\n' "$checksum" "$stage/uv.tgz" | sha256sum --check -
    tar -xOzf "$stage/uv.tgz" "$archive/uv" > "$stage/uv"
    install -m 0755 -- "$stage/uv" "$uv_path"
fi

read -r _ detected_version _ < <("$uv_path" --version)
if [[ "$detected_version" != "$uv_version" ]]; then
    printf 'Unexpected uv version at %s\n' "$uv_path" >&2
    exit 1
fi

if [[ "${1:-}" == --system-python ]]; then
    "$uv_path" sync --locked --inexact --no-python-downloads --python "$(command -v python3)"
else
    python_version="$(tr -d '\r\n' < .python-version)"
    "$uv_path" python install "$python_version"
    "$uv_path" sync --locked --inexact --python "$python_version"
fi
"$project_environment/bin/sentinelfusion" doctor --json
printf '\nStart from the project directory with\n  %q serve\n' "$project_environment/bin/sentinelfusion"
