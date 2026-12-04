#!/usr/bin/env bash
set -euo pipefail

# Installs the oxipng release that oxipng.txt pins as DIRECTORY/tools/oxipng, for this host's target.
#
# Usage: fetch-oxipng.sh DIRECTORY

directory=${1:?Usage: fetch-oxipng.sh DIRECTORY}
pins=$(dirname -- "${BASH_SOURCE[0]}")/oxipng.txt
case $(uname -s) in
    Linux) target=$(uname -m)-unknown-linux-musl ;;
    Darwin) target=aarch64-apple-darwin ;;
esac
# Prints field $2 of the line keyed $1, the second by default.
pin() { awk -v key="$1" -v field="${2:-2}" '$1 == key { print $field }' "$pins"; }
release=$(pin release)
suffix=$(pin "$target" 2)
sha256=$(pin "$target" 3)
url=$(pin url)
url=${url//RELEASE/$release}
url=${url//TARGET/$target}
name=${url##*/}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL -o "$work/$name$suffix" "$url$suffix"
# macOS has shasum and no sha256sum.
echo "$sha256  $work/$name$suffix" | shasum -a 256 -c --quiet -
tar -xf "$work/$name$suffix" -C "$work" "$name/oxipng"
# Apple's install has no GNU -D.
mkdir -p "$directory/tools"
install -m 0755 "$work/$name/oxipng" "$directory/tools/oxipng"
