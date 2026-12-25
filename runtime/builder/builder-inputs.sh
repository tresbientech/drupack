#!/usr/bin/env bash

# build-builder.sh compiles the image from these values and builder-tag.sh
# digests them, so a change reaches the image and its registry tag together.

frankenphp_version=1.14.3
frankenphp_commit=bb45d1618a50efb977b65ba0a44ea16f79d50885
php_version=8.5.14
# FrankenPHP's static build runs the nightly of static-php-cli's v3 branch, so a commit of that branch is the pin.
spc_commit=c5342d032503bc80426c22c2c3b295962d482963
# The SHA-256 of the source archive: the sources that library-versions.txt records, as
# static-php-cli downloaded them. fetch-sources.sh fetches it from tresbientech/drupack-deps.
sources_sha256=ba490701d604dfccf09e4dfae5f8248ef810aab699aaa8effde4721f67b911c9
# FrankenPHP's static-builder.Dockerfile starts from packages-builder-rhel-8:latest.
# Its images published after 2026-11-08 link libstdc++ dynamically, and ICU's
# build tools then fail against RHEL 8's libstdc++.
toolchain_base=ghcr.io/static-php/packages-builder-rhel-8@sha256:efabc1c41e99075282bf8c7bf5c58dc355d8575dfc5915c588475bda944f96b3
# A caller may merge a site's additions into another file.
extensions_file=${EXTENSIONS_FILE:-$(dirname -- "${BASH_SOURCE[0]}")/../extensions/php-extensions.txt}
