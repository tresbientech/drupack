#!/usr/bin/env bash
set -euo pipefail

# Checks out static-php-cli at the commit builder-inputs.sh pins, into DIRECTORY.
# Its composer.lock pins the dependencies a caller installs after.
#
# Usage: fetch-spc.sh DIRECTORY

usage='Usage: fetch-spc.sh DIRECTORY'
directory=${1:?$usage}
builder=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
. "$builder/builder-inputs.sh"

bash "$builder/fetch-commit.sh" "$directory" https://github.com/crazywhalecc/static-php-cli.git "$spc_commit"
# static-php.dev replaces its Windows ICU zip each week, so the patch names the copy
# in tresbientech/drupack-deps that build.ps1 checks.
git -C "$directory" apply "$builder/spc-icu.patch"
# The Unix recipe for libjpeg builds no tools. The runtimes carry its jpegtran.
git -C "$directory" apply "$builder/spc-libjpeg.patch"
