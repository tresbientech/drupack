#!/usr/bin/env bash
set -euo pipefail

# The Python unit tests, which need no built file. build/test/qa.sh and release.yml's
# unit job both run this list.
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
for file in test_shard.py test_environment.py test_app_payload.py test_release_files.py test_targets.py test_native_pack.py test_sbom.py test_release_plan.py test_check_extensions.py test_branch_pins.py test_check_downloads.py test_fetch_sources.py test_digest.py test_compile_keys.py; do
    python3 -m unittest discover -s tests/conformance -p "$file"
done
python3 -m unittest discover -s tests/upstream
