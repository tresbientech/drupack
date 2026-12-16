#!/usr/bin/env bash
set -euo pipefail

# Exits 0 when every red job of RUN's latest attempt found no runner. GitHub
# gives a queued job 15 minutes, then ends it with no step run and an
# annotation; macOS arm64 runners run short since November 2026. A job that a
# cancel stopped carries no annotation, and one such job does not count.
# Reads GITHUB_API and GITHUB_TOKEN.
# Usage: build/release/no-runner.sh RUN

run=${1:?Usage: build/release/no-runner.sh RUN}
api() { curl -fsS --retry 5 --retry-all-errors -H "Authorization: Bearer $GITHUB_TOKEN" "$@"; }

found=
while read -r conclusion url; do
    if api "$url/annotations" | jq -e 'any(.[]; .message | contains("was not acquired by Runner"))' >/dev/null; then
        found=1
    elif [ "$conclusion" != cancelled ]; then
        exit 1
    fi
done < <(api "$GITHUB_API/actions/runs/$run/jobs?filter=latest&per_page=100" | jq -r '.jobs[]
    | select(.conclusion == "failure" or .conclusion == "timed_out" or .conclusion == "cancelled")
    | "\(.conclusion) \(.check_run_url)"')
[ -n "$found" ]
