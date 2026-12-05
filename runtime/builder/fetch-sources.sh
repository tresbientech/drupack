#!/usr/bin/env bash
set -euo pipefail

# Unpacks the source archive that builder-inputs.sh pins into DIRECTORY, static-php-cli's downloads
# folder, so that static-php-cli downloads none of the sources that library-versions.txt records.
#
# Usage: fetch-sources.sh DIRECTORY

directory=${1:?Usage: fetch-sources.sh DIRECTORY}
. "$(dirname -- "${BASH_SOURCE[0]}")/builder-inputs.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 5 -o "$work/sources.tar" "https://github.com/tresbientech/drupack-deps/releases/download/sources/$sources_sha256.tar"
# Every builder runs PHP, and macOS has no sha256sum.
php -r 'exit(hash_file("sha256", $argv[1]) === $argv[2] ? 0 : 1);' "$work/sources.tar" "$sources_sha256" ||
    { printf 'The source archive has another SHA-256 than %s\n' "$sources_sha256" >&2; exit 1; }
mkdir -p "$directory"
tar -xf "$work/sources.tar" -C "$directory"
