"""runtime/builder/fetch-sources.sh, run on a local archive. Run with:

    python3 -m unittest discover -s tests/conformance -p test_fetch_sources.py
"""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

BUILDER = Path(__file__).resolve().parents[2] / "runtime" / "builder"


class FetchSources(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "zlib-1.3.tar.gz").write_bytes(b"zlib")
        self.archive = self.root / "sources.tar"
        with tarfile.open(self.archive, "w") as tar:
            tar.add(self.root / "zlib-1.3.tar.gz", "zlib-1.3.tar.gz")
        # A curl that serves the archive for any address.
        (self.root / "bin").mkdir()
        (self.root / "bin" / "curl").write_text('#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\ncp "$ARCHIVE" "$2"\n')
        (self.root / "bin" / "curl").chmod(0o755)

    def fetch(self, sha256):
        """Runs a copy of the script beside a builder-inputs.sh that pins `sha256`."""
        builder = self.root / "builder"
        builder.mkdir()
        shutil.copy(BUILDER / "fetch-sources.sh", builder)
        inputs = (BUILDER / "builder-inputs.sh").read_text()
        (builder / "builder-inputs.sh").write_text(re.sub(r"(?m)^sources_sha256=.*$", f"sources_sha256={sha256}", inputs))
        return subprocess.run(["bash", str(builder / "fetch-sources.sh"), str(self.root / "downloads")], capture_output=True,
                              text=True, env=os.environ | {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                                                           "ARCHIVE": str(self.archive)})

    def test_the_pinned_archive_fills_the_folder(self):
        result = self.fetch(hashlib.sha256(self.archive.read_bytes()).hexdigest())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "downloads" / "zlib-1.3.tar.gz").read_bytes(), b"zlib")

    def test_another_archive_stops_before_the_unpack(self):
        result = self.fetch("0" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("another SHA-256", result.stderr)
        self.assertFalse((self.root / "downloads").exists())


if __name__ == "__main__":
    unittest.main()
