#!/usr/bin/env bash
set -euo pipefail
umask 077

if (( $# != 1 )); then
    printf '%s\n' 'Usage: bash scripts/scan-image.sh LOCAL_IMAGE' >&2
    exit 2
fi
image_id="$(docker image inspect --format '{{.Id}}' "$1")"
work="$(mktemp -d -t sentinelfusion-scan.XXXXXXXX)"
trap 'rm -f -- "$work/checksums.txt" "$work/scanner.tar.gz" "$work/trivy" "$work/image.tar" "$work/findings.json"; rmdir -- "$work"' EXIT
cd -- "$work"

release=https://github.com/aquasecurity/trivy/releases/download/v0.77.0
archive=trivy_0.77.0_Linux-64bit.tar.gz
curl --proto '=https' --retry 2 --max-time 90 -fsSL "$release/trivy_0.77.0_checksums.txt" -o checksums.txt
printf '%s  %s\n' 8bae635124385ea8e63dfbf5308ea30df8de6326a01be38368360b67de65977a checksums.txt | sha256sum --check -
curl --proto '=https' --retry 2 --max-time 150 -fsSL "$release/$archive" -o scanner.tar.gz
checksum="$(awk -v file="$archive" '$2 == file {print $1}' checksums.txt)"
test -n "$checksum"
printf '%s  %s\n' "$checksum" scanner.tar.gz | sha256sum --check -
tar -xOzf scanner.tar.gz trivy >trivy
chmod 0700 trivy
export TRIVY_CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/sentinelfusion/trivy"
./trivy image --download-db-only --disable-telemetry --skip-version-check --no-progress --timeout 180s

docker image save --output image.tar "$image_id"
./trivy image --input image.tar --offline-scan --skip-db-update --skip-java-db-update \
    --skip-check-update --disable-telemetry --skip-version-check --no-progress \
    --scanners vuln,secret --severity CRITICAL,HIGH --format json --output findings.json --timeout 180s

python3 - "$image_id" <<'PY'
import json
import sys
from collections import Counter
from pathlib import Path

results = json.loads(Path("findings.json").read_text())["Results"]
advisories = [
    issue for result in results for issue in result.get("Vulnerabilities", ())
]
secrets = sum(len(result.get("Secrets", ())) for result in results)
print("Local image:", sys.argv[1])
print("Advisories:", dict(Counter(issue["Severity"] for issue in advisories)))
print("HIGH/CRITICAL secret findings:", secrets)
for issue in sorted({
    (item["PkgName"], item["VulnerabilityID"], item.get("FixedVersion", ""))
    for item in advisories
}):
    print(*issue)
raise SystemExit(bool(advisories or secrets))
PY
