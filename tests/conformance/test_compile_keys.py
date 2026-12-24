"""The files and the pins behind the three keys of a runtime compile. Run with:

    python3 -m unittest discover -s tests/conformance -p test_compile_keys.py
"""

import posixpath
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUTS = (ROOT / "runtime/builder/builder-inputs.sh").read_text()
# A comment of builder-tag.sh can have the name of a file that the key lacks.
TAG = "\n".join(line for line in (ROOT / "runtime/builder/builder-tag.sh").read_text().splitlines() if line.lstrip()[:1] != "#")
(DIGEST,) = re.findall(r"^printf .*?sha256sum", TAG, re.M | re.S)
# The scripts that compile on one platform alone.
OWN = {
    "linux": {"runtime/builder/build-builder.sh", "runtime/builder/spc-craft.sh"},
    "macos": {"build/macos/build.sh"},
    "windows": {"build/windows/build.ps1"},
}


def calls(platform):
    """The files of each hashFiles call in the action of the platform."""
    action = (ROOT / f".github/actions/runtime-{platform}/action.yml").read_text()
    return [set(re.findall(r"'([^']+)'", call)) for call in re.findall(r"hashFiles\(([^)]*)\)", action)]


class CompileKeys(unittest.TestCase):
    def test_a_shared_file_is_in_all_three_keys(self):
        paths = re.findall(r"\$directory/([\w./-]+)", TAG) + re.findall(r"^extensions_file=.*\)/([\w./-]+)\}$", INPUTS, re.M)
        linux = {posixpath.normpath(f"runtime/builder/{path}") for path in paths}
        self.assertLessEqual(OWN["linux"], linux)
        for platform in ("macos", "windows"):
            (compile_key,) = [files for files in calls(platform) if OWN[platform] <= files]
            self.assertEqual(compile_key - OWN[platform], linux - OWN["linux"], platform)

    def test_each_hashed_path_is_a_file(self):
        # hashFiles skips a path with no file, and prints nothing.
        for platform in ("macos", "windows"):
            missing = [path for files in calls(platform) for path in sorted(files) if not (ROOT / path).is_file()]
            self.assertEqual(missing, [], platform)

    def test_the_linux_key_hashes_each_pin_and_each_list(self):
        # frankenphp_commit changes with frankenphp_version, unless two tags are on one commit.
        # extensions_file is a path, and builder-tag.sh hashes its list as $extensions.
        pins = set(re.findall(r"^(\w+)=", INPUTS, re.M)) - {"frankenphp_version", "extensions_file"}
        self.assertEqual((pins | {"extensions", "extension_libs", "recipe"}) - set(re.findall(r"\$(\w+)", DIGEST)), set())
