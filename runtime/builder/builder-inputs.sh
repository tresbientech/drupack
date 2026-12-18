#!/usr/bin/env bash

# build-builder.sh compiles the image from these values and builder-tag.sh
# digests them, so a change reaches the image and its registry tag together.

frankenphp_version=1.14.2
frankenphp_commit=8a98937b7884166142b1afa02639fc14145cc34e
php_version=8.5.14
# FrankenPHP's static build runs the nightly of static-php-cli's v3 branch, so a commit of that branch is the pin.
spc_commit=56412ae2adb07353622d6382a41a1722053073b2
# The SHA-256 of the source archive: the sources that library-versions.txt records, as
# static-php-cli downloaded them. fetch-sources.sh fetches it from tresbientech/drupack-deps.
sources_sha256=1addaca1c98fb50791f0e25f01c84bc815c5ee7bbb36b4a40e2e7b8c8455e42e
# FrankenPHP's static-builder.Dockerfile starts from packages-builder-rhel-8:latest.
# Its images published after 2026-11-08 link libstdc++ dynamically, and ICU's
# build tools then fail against RHEL 8's libstdc++.
toolchain_base=ghcr.io/static-php/packages-builder-rhel-8@sha256:efabc1c41e99075282bf8c7bf5c58dc355d8575dfc5915c588475bda944f96b3
# A caller may merge a site's additions into another file.
extensions_file=${EXTENSIONS_FILE:-$(dirname -- "${BASH_SOURCE[0]}")/../extensions/php-extensions.txt}
