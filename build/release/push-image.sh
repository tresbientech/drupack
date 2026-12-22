#!/usr/bin/env bash
set -euo pipefail

# Pushes IMAGE, three times at most. On 2026-12-22, ghcr.io ended three of seven
# pushes with "unknown blob", and a restart of the job passed.
# Usage: build/release/push-image.sh IMAGE

image=${1:?Usage: build/release/push-image.sh IMAGE}
for pause in 20 60; do
    docker push "$image" && exit
    echo "The push failed. The next one starts in $pause seconds." >&2
    sleep "$pause"
done
docker push "$image"
