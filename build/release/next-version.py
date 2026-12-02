#!/usr/bin/env python3
"""Prints the version a release takes. With no argument, the highest version tag
with its last number raised by one, 1.0.0-alpha2 to 1.0.0-alpha3, 1.0.0 to 1.0.1.
With one, that version, once it has a tag's form and sorts above every tag. With
--last, the highest version tag, which a bump builds on.

    python3 build/release/next-version.py
    python3 build/release/next-version.py 1.0.0-beta1
    python3 build/release/next-version.py --last
"""

import re
import subprocess
import sys

from upstream import release_key

# The forms release_key orders, without the v prefix and the capitals it also reads.
TAG = re.compile(r"\d+\.\d+\.\d+(-(alpha|beta|rc)\d+)?")


def highest(tags):
    return max(tags, key=release_key)


def next_version(tags):
    return re.sub(r"\d+$", lambda number: str(int(number[0]) + 1), highest(tags))


def named_version(version, tags):
    # The version arrives from a workflow dispatch input.
    if TAG.fullmatch(version) is None:
        sys.exit(f"{version!r} is not a version tag such as 1.0.0 or 1.0.0-beta1")
    if release_key(version) <= release_key(highest(tags)):
        sys.exit(f"{version} does not sort above {highest(tags)}, the highest tag")
    return version


def main():
    tags = subprocess.run(["git", "tag", "--list"], check=True, capture_output=True, text=True).stdout.split()
    if sys.argv[1:] == ["--last"]:
        version = highest(tags)
    else:
        version = named_version(sys.argv[1], tags) if len(sys.argv) > 1 else next_version(tags)
    sys.stdout.write(version + "\n")


if __name__ == "__main__":
    main()
