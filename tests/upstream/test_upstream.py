"""build/release/upstream.py against copies of the real pin files and recorded indexes.
Run with:

    python3 -m unittest discover -s tests/upstream
"""

import ast
import base64
import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("upstream", ROOT / "build" / "release" / "upstream.py")
upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upstream)

PINNED = [upstream.BUILDER_INPUTS, upstream.WINDOWS_BUILD, upstream.RELEASE_WORKFLOW, upstream.DOCKERFILE, *upstream.GO_MODS,
          upstream.LAUNCHER_SUM, upstream.CA_BUNDLE, "build/test/go-tests.sh", upstream.LIBRARY_VERSIONS,
          upstream.EXTENSIONS_LIST, *upstream.EXTENSION_LISTS, upstream.SQLITE_PATCH, upstream.BRANCH_PINS,
          upstream.OXIPNG_PINS]
# Each source whose move starts a release, by its function in upstream.py.
CARRIED = ("php", "composer", "frankenphp", "go", "ca_bundle", "sqlite", "libraries", "libaom", "oxipng")
COMMIT = "c0ffee" * 6 + "c0ff"
SPC_COMMIT = "5bc" * 13 + "5"
TOOL_SHA = "70" * 32
IMAGE_DIGEST = "d1" * 32
# The pins a probe that moved nothing answers, read from the real pin files.
PINS = {"php": upstream.read(upstream.BUILDER_INPUTS, upstream.PHP_PIN),
        **dict(zip(("frankenphp", "frankenphp_commit"), upstream.read(upstream.BUILDER_INPUTS, upstream.FRANKENPHP_PIN))),
        "spc": upstream.read(upstream.BUILDER_INPUTS, upstream.SPC_PIN), "sqlite": upstream.read(upstream.SQLITE_PATCH, upstream.SQLITE_PIN)}


def record(name, release, content):
    """The versions file line of a source the stub serves."""
    return f"{name} {release} {name}.tar.gz {hashlib.sha256(content).hexdigest()}\n"


def rsa_key(directory, name):
    """An RSA private key at directory/name.pem and its public half at directory/name.pub."""
    private, public = directory / f"{name}.pem", directory / f"{name}.pub"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", private],
                   check=True, capture_output=True)
    subprocess.run(["openssl", "pkey", "-in", private, "-pubout", "-out", public], check=True, capture_output=True)
    return private, public


class Bumper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        keys = tempfile.TemporaryDirectory()
        cls.addClassCleanup(keys.cleanup)
        cls.signer, cls.composer_key = rsa_key(Path(keys.name), "composer")
        cls.stranger, _ = rsa_key(Path(keys.name), "stranger")

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tree = Path(scratch.name)
        for path in PINNED:
            (self.tree / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / path, self.tree / path)
        (self.tree / upstream.COMPOSER_KEY).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.composer_key, self.tree / upstream.COMPOSER_KEY)
        self.addCleanup(setattr, upstream, "ROOT", upstream.ROOT)
        self.addCleanup(setattr, upstream, "fetch", upstream.fetch)
        self.addCleanup(setattr, upstream, "download", upstream.download)
        self.addCleanup(setattr, upstream, "head", upstream.head)
        self.addCleanup(setattr, upstream, "run_go", upstream.run_go)
        self.addCleanup(setattr, upstream, "run_spc", upstream.run_spc)
        upstream.ROOT = self.tree
        self.php = upstream.read(upstream.BUILDER_INPUTS, r"^php_version=(.+)$")
        self.indexes = {}
        self.archives = {}
        upstream.fetch = self.fetch
        upstream.download = self.download
        upstream.head = self.head
        self.digest = "sha256:" + IMAGE_DIGEST
        self.manifests = []

    def fetch(self, url):
        if url not in self.indexes:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return self.indexes[url]

    def download(self, url):
        if url not in self.archives:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return self.archives[url]

    def head(self, url, headers):
        if headers.get("Authorization") != "Bearer pull-token":
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        self.manifests.append(url.removeprefix(upstream.DOCKER_MANIFESTS))
        return {"Docker-Content-Digest": self.digest}

    def serve_php(self, line_version, major_version=None):
        self.indexes[upstream.PHP_RELEASES + "8.5"] = json.dumps({"version": line_version})
        self.indexes[upstream.PHP_RELEASES + "8"] = json.dumps({"version": major_version or line_version})

    def run_bumper(self, source=upstream.php):
        summary = upstream.Summary()
        source(summary)
        return summary

    def serve_frankenphp(self, *tags, annotated=True, spc=SPC_COMMIT, go_mod="go 1.1\n"):
        self.indexes[upstream.SPC_BRANCH] = json.dumps({"commit": {"sha": spc}})
        self.indexes[f"{upstream.FRANKENPHP_RAW}/{COMMIT}/caddy/go.mod"] = f"module example\n\n{go_mod}"
        api = upstream.FRANKENPHP_API
        self.indexes[f"{api}/releases?per_page=100"] = json.dumps(
            [{"tag_name": tag, "draft": False, "prerelease": False} for tag in tags])
        for tag in tags:
            if annotated:
                self.indexes[f"{api}/git/ref/tags/{tag}"] = json.dumps({"object": {"type": "tag", "sha": "a" * 40}})
                self.indexes[f"{api}/git/tags/{'a' * 40}"] = json.dumps({"object": {"type": "commit", "sha": COMMIT}})
            else:
                self.indexes[f"{api}/git/ref/tags/{tag}"] = json.dumps({"object": {"type": "commit", "sha": COMMIT}})

    def serve_go(self, *versions, go_mod="go 1.1\n", stable=True):
        """Lists `versions` on go.dev, and `go_mod` as the caddy/go.mod of the pinned FrankenPHP commit."""
        pinned = upstream.read(upstream.BUILDER_INPUTS, upstream.FRANKENPHP_PIN)[1]
        self.indexes[f"{upstream.FRANKENPHP_RAW}/{pinned}/caddy/go.mod"] = f"module example\n\n{go_mod}"
        self.indexes[upstream.GO_RELEASES] = json.dumps([{"version": v, "stable": stable} for v in versions])
        self.indexes[upstream.DOCKER_AUTH] = json.dumps({"token": "pull-token"})

    def go_pins(self):
        return {path: upstream.read(path, upstream.GO_LINE) for path in upstream.GO_MODS} | {
            upstream.RELEASE_WORKFLOW: upstream.read(upstream.RELEASE_WORKFLOW, upstream.GO_PIN),
            upstream.DOCKERFILE: upstream.read(upstream.DOCKERFILE, upstream.GO_IMAGE_PIN)[0],
        }

    def text(self, path):
        return (self.tree / path).read_text()

    def newer_patch(self):
        major, minor, patch = self.php.split(".")
        return f"{major}.{minor}.{int(patch) + 1}"

    def test_a_newer_patch_rewrites_the_php_pin(self):
        newer = self.newer_patch()
        self.serve_php(newer)
        summary = self.run_bumper()
        self.assertEqual(summary.rows, [("PHP", self.php, newer, "bumped")])
        self.assertIn(f"\nphp_version={newer}\n", self.text(upstream.BUILDER_INPUTS))

    def test_the_current_version_writes_nothing(self):
        self.serve_php(self.php)
        before = {path: self.text(path) for path in PINNED}
        summary = self.run_bumper()
        self.assertEqual(summary.rows, [("PHP", self.php, self.php, "current")])
        self.assertEqual({path: self.text(path) for path in PINNED}, before)

    def test_a_newer_minor_is_reported_as_a_major(self):
        self.serve_php(self.php, major_version="8.6.0")
        summary = self.run_bumper()
        self.assertEqual(summary.notes, ["MAJOR PHP 8.6.0 is out, outside the 8.5 line"])
        self.assertIn("MAJOR PHP 8.6.0", summary.render())

    def test_a_malformed_version_from_php_net_stops_the_run(self):
        self.serve_php("8.5.x<script>")
        with self.assertRaises(SystemExit):
            self.run_bumper()

    def test_a_pin_matching_twice_stops_the_run(self):
        path = self.tree / upstream.BUILDER_INPUTS
        path.write_text(path.read_text() + f"php_version={self.php}\n")
        self.serve_php(self.newer_patch())
        with self.assertRaises(SystemExit):
            self.run_bumper()

    def test_a_pin_matching_nowhere_stops_the_run(self):
        path = self.tree / upstream.BUILDER_INPUTS
        path.write_text(re.sub(r"^php_version=.*$", "", path.read_text(), flags=re.MULTILINE))
        self.serve_php(self.newer_patch())
        with self.assertRaises(SystemExit):
            self.run_bumper()

    def test_a_newer_frankenphp_rewrites_version_and_commit(self):
        self.serve_frankenphp("v1.99.0", "v1.12.7")
        summary = self.run_bumper(upstream.frankenphp)
        self.assertEqual(summary.rows[0][2:], ("1.99.0", "bumped"))
        inputs = self.text(upstream.BUILDER_INPUTS)
        self.assertIn("\nfrankenphp_version=1.99.0\n", inputs)
        self.assertIn(f"\nfrankenphp_commit={COMMIT}\n", inputs)
        self.assertIn(f"\nspc_commit={SPC_COMMIT}\n", inputs)
        self.assertEqual(summary.rows[1][0::3], ("static-php-cli", "bumped"))

    def newer_go(self):
        current = upstream.read(upstream.RELEASE_WORKFLOW, upstream.GO_PIN)
        line, patch = current.rsplit(".", 1)
        return current, f"{line}.{int(patch) + 1}"

    def test_a_newer_go_patch_rewrites_every_go_pin(self):
        current, newer = self.newer_go()
        self.serve_go(f"go{newer}", f"go{current}")
        summary = self.run_bumper(upstream.go)
        self.assertEqual(set(self.go_pins().values()), {newer})
        self.assertEqual(upstream.read(upstream.DOCKERFILE, upstream.GO_IMAGE_PIN)[1], IMAGE_DIGEST)
        self.assertEqual(self.manifests, [f"{newer}-bookworm"])
        self.assertEqual(summary.rows, [("Go", current, newer, "bumped")])

    def test_a_newer_go_line_in_frankenphp_takes_its_newest_patch(self):
        self.serve_go("go1.99.5", "go1.99.4", go_mod="go 1.99.3\n")
        self.run_bumper(upstream.go)
        self.assertEqual(set(self.go_pins().values()), {"1.99.5"})

    def test_a_go_line_without_a_patch_admits_its_first_release(self):
        self.serve_go("go1.99.0", go_mod="go 1.99\n")
        self.run_bumper(upstream.go)
        self.assertEqual(set(self.go_pins().values()), {"1.99.0"})

    def test_the_newest_listed_go_writes_nothing(self):
        current, _ = self.newer_go()
        self.serve_go(f"go{current}")
        before = self.go_pins()
        summary = self.run_bumper(upstream.go)
        self.assertEqual(self.go_pins(), before)
        self.assertEqual(summary.rows, [("Go", current, current, "current")])

    def test_unstable_and_malformed_go_releases_are_skipped(self):
        current, newer = self.newer_go()
        self.serve_go(f"go{current}")
        listed = json.loads(self.indexes[upstream.GO_RELEASES])
        listed += [{"version": f"go{newer}", "stable": False}, {"version": f"go{newer}rc1", "stable": True},
                   {"version": f"go{newer}.1", "stable": True}, {"stable": True}]
        self.indexes[upstream.GO_RELEASES] = json.dumps(listed)
        before = self.go_pins()
        self.run_bumper(upstream.go)
        self.assertEqual(self.go_pins(), before)

    def test_no_listed_release_at_the_frankenphp_floor_stops_the_run(self):
        self.serve_go("go1.99.2", go_mod="go 1.99.3\n")
        before = self.go_pins()
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.go)
        self.assertEqual(self.go_pins(), before)

    def test_a_malformed_go_line_stops_the_run(self):
        for go_mod in ("go 1.99rc1\n", "", "go 1.99.3\ngo 1.99.4\n"):
            with self.subTest(go_mod), self.assertRaises(SystemExit):
                self.serve_go("go1.99.4", go_mod=go_mod)
                self.run_bumper(upstream.go)

    def test_a_malformed_image_digest_stops_the_run_before_any_write(self):
        _, newer = self.newer_go()
        self.serve_go(f"go{newer}")
        before = self.go_pins()
        for digest in (None, "sha256:" + "d1" * 31, "sha512:" + "d1" * 32):
            with self.subTest(digest), self.assertRaises(SystemExit):
                self.digest = digest
                self.run_bumper(upstream.go)
            self.assertEqual(self.go_pins(), before)

    def serve_tools(self, **versions):
        """Answers each Go tool's latest version: `versions` by name, its pin for any other."""
        for name, module, path in upstream.GO_TOOLS:
            version = versions.get(name, "v" + upstream.read(path, upstream.tool_pin(name, module)))
            self.indexes[f"{upstream.GO_PROXY}{module}/@latest"] = json.dumps({"Version": version})

    def tool_pins(self):
        return {name: upstream.read(path, upstream.tool_pin(name, module)) for name, module, path in upstream.GO_TOOLS}

    def test_a_newer_tool_release_rewrites_its_pin(self):
        current = self.tool_pins()
        self.serve_tools(govulncheck="v1.99.0")
        summary = self.run_bumper(upstream.tools)
        self.assertEqual(self.tool_pins(), current | {"govulncheck": "1.99.0"})
        self.assertEqual(summary.rows, [
            ("golangci-lint", current["golangci-lint"], current["golangci-lint"], "current"),
            ("govulncheck", current["govulncheck"], "1.99.0", "bumped")])

    def test_current_tool_releases_write_nothing(self):
        before = self.tool_pins()
        self.serve_tools()
        self.run_bumper(upstream.tools)
        self.assertEqual(self.tool_pins(), before)

    def test_a_malformed_tool_version_stops_the_run(self):
        for version in ("v2.99.0-rc.1", "2.99.0", None):
            with self.subTest(version), self.assertRaises(SystemExit):
                self.serve_tools(**{"golangci-lint": version})
                self.run_bumper(upstream.tools)

    def test_a_current_frankenphp_leaves_static_php_cli_alone(self):
        current = upstream.read(upstream.BUILDER_INPUTS, r"^frankenphp_version=(.+)$")
        pinned = upstream.read(upstream.BUILDER_INPUTS, upstream.SPC_PIN)
        self.serve_frankenphp(f"v{current}")
        self.run_bumper(upstream.frankenphp)
        self.assertEqual(upstream.read(upstream.BUILDER_INPUTS, upstream.SPC_PIN), pinned)

    def test_a_static_php_cli_head_that_is_no_commit_stops_the_run(self):
        self.serve_frankenphp("v1.99.0", spc="main")
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.frankenphp)

    def test_a_lightweight_frankenphp_tag_names_its_commit_directly(self):
        self.serve_frankenphp("v1.99.0", annotated=False)
        self.run_bumper(upstream.frankenphp)
        self.assertIn(f"\nfrankenphp_commit={COMMIT}\n", self.text(upstream.BUILDER_INPUTS))

    def test_frankenphp_2_is_reported_and_not_taken(self):
        current = upstream.read(upstream.BUILDER_INPUTS, r"^frankenphp_version=(.+)$")
        self.serve_frankenphp("v2.0.0", f"v{current}")
        summary = self.run_bumper(upstream.frankenphp)
        self.assertEqual(summary.rows, [("FrankenPHP", current, current, "current")])
        self.assertEqual(summary.notes, ["MAJOR FrankenPHP 2.0.0 is out, outside the 1 line"])

    def serve_composer(self, *versions, signer=None, sig=None):
        """Lists `versions` as Composer's stable releases, each with a phar signed by `signer`,
        the kept key's own by default, or with `sig` as its composer.phar.sig."""
        self.indexes[upstream.COMPOSER_VERSIONS] = json.dumps({"stable": [{"version": v} for v in versions]})
        for version in versions:
            phar = f"phar {version}".encode()
            self.archives[f"{upstream.COMPOSER_DOWNLOAD}{version}/composer.phar"] = phar
            signature = subprocess.run(["openssl", "dgst", "-sha384", "-sign", signer or self.signer],
                                       input=phar, capture_output=True, check=True).stdout
            self.indexes[f"{upstream.COMPOSER_DOWNLOAD}{version}/composer.phar.sig"] = (
                sig if sig is not None else json.dumps({"sha384": base64.b64encode(signature).decode()}))

    def composer_pin(self):
        return upstream.read(upstream.DOCKERFILE, upstream.COMPOSER_PIN)[0]

    def test_a_newer_signed_composer_rewrites_its_version_and_checksum(self):
        current = self.composer_pin()
        self.serve_composer("2.99.0", "2.2.32")
        summary = self.run_bumper(upstream.composer)
        self.assertEqual(summary.rows, [("Composer", current, "2.99.0", "bumped")])
        self.assertEqual(self.composer_pin(), "2.99.0")
        self.assertEqual(upstream.read(upstream.DOCKERFILE, upstream.COMPOSER_PIN)[1], hashlib.sha256(b"phar 2.99.0").hexdigest())

    def test_a_composer_signed_by_another_key_stops_the_run_before_its_pins(self):
        self.serve_composer("2.99.0", signer=self.stranger)
        before = self.text(upstream.DOCKERFILE)
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.composer)
        self.assertEqual(self.text(upstream.DOCKERFILE), before)

    def test_a_malformed_composer_signature_stops_the_run_before_its_pins(self):
        for sig in ('{"sha384": "not base64!"}', "{}", "not json"):
            with self.subTest(sig=sig):
                self.serve_composer("2.99.0", sig=sig)
                before = self.text(upstream.DOCKERFILE)
                with self.assertRaises(SystemExit):
                    self.run_bumper(upstream.composer)
                self.assertEqual(self.text(upstream.DOCKERFILE), before)

    def test_the_current_composer_writes_nothing(self):
        current = self.composer_pin()
        self.serve_composer(current, "2.2.32")
        before = self.text(upstream.DOCKERFILE)
        summary = self.run_bumper(upstream.composer)
        self.assertEqual(summary.rows, [("Composer", current, current, "current")])
        self.assertEqual(self.text(upstream.DOCKERFILE), before)

    def test_a_malformed_composer_version_stops_the_run(self):
        self.serve_composer("2.99.0;id")
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.composer)

    def test_composer_3_is_reported_and_not_taken(self):
        current = self.composer_pin()
        self.serve_composer("3.0.0", current)
        summary = self.run_bumper(upstream.composer)
        self.assertEqual(summary.rows, [("Composer", current, current, "current")])
        self.assertEqual(summary.notes, ["MAJOR Composer 3.0.0 is out, outside the 2 line"])

    def serve_ca(self, date="Thu Nov  5 04:12:01 2099", roots=2, checksum=None, header=None):
        """Publishes a CA bundle of `roots` certificates, and returns it."""
        root = "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"
        first = header if header is not None else f"## Certificate data from Mozilla as of: {date} GMT\n"
        bundle = (first + root * roots).encode()
        self.archives[upstream.CA_RELEASE] = bundle
        self.indexes[upstream.CA_CHECKSUM] = f"{checksum or hashlib.sha256(bundle).hexdigest()}  cacert.pem\n"
        return bundle

    def ca_pins(self):
        return (self.tree / upstream.CA_BUNDLE).read_bytes(), self.text(upstream.DOCKERFILE)

    def ca_day(self):
        return upstream.ca_date(self.text(upstream.CA_BUNDLE)).date().isoformat()

    def test_a_newer_ca_extract_rewrites_the_bundle_and_its_note(self):
        current = self.ca_day()
        bundle = self.serve_ca()
        summary = self.run_bumper(upstream.ca_bundle)
        self.assertEqual((self.tree / upstream.CA_BUNDLE).read_bytes(), bundle)
        self.assertEqual(upstream.read(upstream.DOCKERFILE, upstream.CA_PIN), (hashlib.sha256(bundle).hexdigest(), "2"))
        self.assertEqual(summary.rows, [("CA bundle", current, "2099-11-05", "bumped")])

    def test_a_ca_extract_that_is_not_newer_writes_nothing(self):
        before = self.ca_pins()
        same = upstream.read(upstream.CA_BUNDLE, upstream.CA_DATE)
        for date in (same, "Mon Jan  1 00:00:00 2001"):
            with self.subTest(date):
                self.serve_ca(date)
                summary = self.run_bumper(upstream.ca_bundle)
                self.assertEqual(summary.rows[0][3], "current")
                self.assertEqual(self.ca_pins(), before)

    def test_a_ca_bundle_that_fails_its_checksum_stops_the_run_before_any_write(self):
        before = self.ca_pins()
        self.serve_ca(checksum="ab" * 32)
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.ca_bundle)
        self.assertEqual(self.ca_pins(), before)

    def test_a_malformed_ca_bundle_stops_the_run_before_any_write(self):
        before = self.ca_pins()
        cases = {"no certificate": {"roots": 0}, "no date": {"header": ""}, "a bad date": {"date": "soon"}}
        for name, bundle in cases.items():
            with self.subTest(name), self.assertRaises(SystemExit):
                self.serve_ca(**bundle)
                self.run_bumper(upstream.ca_bundle)
            self.assertEqual(self.ca_pins(), before)

    def move_modules(self, go_line=None):
        """Stands in for go: raises golang.org/x/sys, and the go line when `go_line` is set."""
        self.go_calls = []

        def run_go(*arguments):
            self.go_calls.append(arguments)
            path = self.tree / upstream.LAUNCHER_MOD
            text = re.sub(r"(golang\.org/x/sys) v\S+", r"\1 v9.9.9", path.read_text())
            path.write_text(re.sub(r"^go .+$", f"go {go_line}", text, flags=re.MULTILINE) if go_line else text)
            (self.tree / upstream.LAUNCHER_SUM).write_text("moved\n")
        upstream.run_go = run_go

    def test_go_modules_move_inside_their_majors(self):
        current = upstream.go_requirements()["golang.org/x/sys"]
        self.move_modules()
        summary = self.run_bumper(upstream.go_modules)
        self.assertEqual(summary.rows, [("golang.org/x/sys", current, "v9.9.9", "bumped")])
        self.assertEqual(self.go_calls, [("get", "-u", "-t", "./..."), ("mod", "tidy")])
        self.assertEqual(self.text(upstream.LAUNCHER_SUM), "moved\n")

    def test_go_modules_that_need_a_newer_go_wait_for_it(self):
        line = upstream.read(upstream.LAUNCHER_MOD, upstream.GO_LINE)
        before = self.text(upstream.LAUNCHER_MOD), self.text(upstream.LAUNCHER_SUM)
        self.move_modules("9.9.9")
        summary = self.run_bumper(upstream.go_modules)
        self.assertEqual(summary.rows, [("Go modules", line, "9.9.9", "waits for that Go")])
        self.assertEqual((self.text(upstream.LAUNCHER_MOD), self.text(upstream.LAUNCHER_SUM)), before)

    def serve_sqlite(self, *products):
        """Lists each (release, path) of `products` as a sqlite-autoconf on sqlite.org, among its other products."""
        lines = ["PRODUCT,VERSION,RELATIVE-URL,SIZE-IN-BYTES,SHA3-HASH", "PRODUCT,3.99.9,2099/sqlite-src-3990900.zip,14899528,877c"]
        lines += [f"PRODUCT,{release},{path},3332984,b6ce" for release, path in products]
        self.indexes[upstream.SQLITE_DOWNLOADS] = "<!-- Download product data for scripts to read\n" + "\n".join(lines) + "\n-->\n"

    def sqlite_pin(self):
        return upstream.read(upstream.SQLITE_PATCH, upstream.SQLITE_PIN)

    def test_a_newer_sqlite_rewrites_the_url_of_the_patch(self):
        pinned = self.sqlite_pin()
        self.serve_sqlite(("3.99.9", "2099/sqlite-autoconf-3990900.tar.gz"))
        summary = self.run_bumper(upstream.sqlite)
        self.assertEqual(summary.rows, [("SQLite", upstream.sqlite_release(pinned), "3.99.9", "bumped")])
        self.assertEqual(self.sqlite_pin(), "2099/sqlite-autoconf-3990900.tar.gz")
        self.assertEqual(self.text(upstream.SQLITE_PATCH).replace("2099/sqlite-autoconf-3990900.tar.gz", pinned),
                         (ROOT / upstream.SQLITE_PATCH).read_text())

    def test_a_sqlite_at_or_under_the_patch_writes_nothing(self):
        pinned = self.sqlite_pin()
        current = upstream.sqlite_release(pinned)
        for release, path in ((current, pinned), ("3.8.11", "2015/sqlite-autoconf-3081100.tar.gz")):
            with self.subTest(release):
                self.serve_sqlite((release, path))
                summary = self.run_bumper(upstream.sqlite)
                self.assertEqual(summary.rows, [("SQLite", current, release, "current")])
                self.assertEqual(self.sqlite_pin(), pinned)

    def test_a_malformed_sqlite_product_list_stops_the_run(self):
        pinned = self.sqlite_pin()
        twice = ("3.99.9", "2099/sqlite-autoconf-3990900.tar.gz"), ("3.99.8", "2099/sqlite-autoconf-3990800.tar.gz")
        for products in ((), twice, (("3.99.9", "2099/sqlite-autoconf-3990800.tar.gz"),), (("3.99.x", "2099/sqlite-autoconf-3990900.tar.gz"),)):
            with self.subTest(products):
                self.serve_sqlite(*products)
                with self.assertRaises(SystemExit):
                    self.run_bumper(upstream.sqlite)
                self.assertEqual(self.sqlite_pin(), pinned)

    def test_a_sqlite_outside_the_3_line_is_noted_and_not_written(self):
        pinned = self.sqlite_pin()
        self.serve_sqlite(("4.0.0", "2099/sqlite-autoconf-4000000.tar.gz"))
        summary = self.run_bumper(upstream.sqlite)
        self.assertEqual(summary.notes, ["MAJOR SQLite 4.0.0 is out, outside the 3 line"])
        self.assertEqual([row[3] for row in summary.rows], ["current"])
        self.assertEqual(self.sqlite_pin(), pinned)

    def libraries(self, summary):
        """Records what the probe downloads, as upstream.yml's two jobs do between them."""
        answers = json.loads(json.dumps(upstream.probe(self.tree / "sources.tar")))
        upstream.libraries(summary, answers["libraries"], answers["sources"])

    def serve_spc(self, sources, recorded=""):
        """Stands in for static-php-cli's download. `sources` maps an artifact to its release (None for a fixed URL)
        and the bytes of its file, or to the cache type of a source with no file, such as local. `recorded` is the
        versions file. The probe's pin picks, which their own tests cover, pick nothing here."""
        (self.tree / upstream.LIBRARY_VERSIONS).write_text(recorded)
        (self.tree / upstream.EXTENSION_LISTS[0]).write_text("curl   # a comment\nzlib\n")
        (self.tree / upstream.EXTENSION_LISTS[1]).write_text("watcher\n")
        for name in ("php", "frankenphp", "sqlite"):
            self.addCleanup(setattr, upstream, name, getattr(upstream, name))
            setattr(upstream, name, lambda summary: None)
        self.spc_calls = []

        def run_spc(directory, *arguments):
            self.spc_calls.append(arguments)
            folder = directory / "downloads"
            folder.mkdir(parents=True)
            cache = {}
            for name, source in sources.items():
                if isinstance(source, str):
                    cache[name] = {"source": {"cache_type": source, "dirname": name, "version": None}, "binary": []}
                    continue
                (folder / f"{name}.tar.gz").write_bytes(source[1])
                cache[name] = {"source": {"cache_type": "archive", "filename": f"{name}.tar.gz", "version": source[0],
                                          "hash": "unread"}, "binary": []}
            (folder / ".cache.json").write_text(json.dumps(cache))
            return "a log line\n"
        upstream.run_spc = run_spc

    def test_a_library_release_rewrites_its_line(self):
        self.serve_spc({"zlib": ("v1.4", b"zlib"), "curl": ("curl-8_23_0", b"curl 8.23")},
                       recorded=record("curl", "curl-8_22_0", b"curl 8.22") + record("zlib", "v1.4", b"zlib"))
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows, [("curl", "curl-8_22_0", "curl-8_23_0", "bumped"), ("zlib", "v1.4", "v1.4", "current")])
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("curl", "curl-8_23_0", b"curl 8.23") + record("zlib", "v1.4", b"zlib"))
        self.assertEqual(upstream.read(upstream.BUILDER_INPUTS, upstream.SOURCES_PIN),
                         hashlib.sha256((self.tree / "sources.tar").read_bytes()).hexdigest())
        self.assertEqual(self.spc_calls[0][:6], ("download", f"--with-php={self.php}", "--for-packages=php-embed,ext-curl,ext-zlib,watcher",
                                                 "--source-only", "--no-alt", "--retry=5"))
        # Each branch pin the Linux build compiles, and none of the Windows build's alone.
        self.assertEqual([argument.split(":")[0] for argument in self.spc_calls[0][6:]],
                         ["--custom-local=ext-yaml", "--custom-local=libaom", "--custom-local=libargon2"])

    def test_recorded_sources_write_nothing(self):
        recorded = record("curl", "curl-8_23_0", b"curl") + record("zlib", "v1.4", b"zlib")
        self.serve_spc({"curl": ("curl-8_23_0", b"curl"), "zlib": ("v1.4", b"zlib")}, recorded=recorded)
        summary = self.run_bumper(self.libraries)
        self.assertEqual({row[3] for row in summary.rows}, {"current"})
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), recorded)
        self.assertEqual(self.text(upstream.BUILDER_INPUTS), (ROOT / upstream.BUILDER_INPUTS).read_text())

    def test_a_file_that_changed_under_its_release_shows_both_hashes(self):
        old, new = hashlib.sha256(b"zlib").hexdigest(), hashlib.sha256(b"zlib again").hexdigest()
        self.serve_spc({"zlib": ("v1.4", b"zlib again")}, recorded=record("zlib", "v1.4", b"zlib"))
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows, [("zlib", f"v1.4 (sha256:{old[:12]})", f"v1.4 (sha256:{new[:12]})", "bumped")])
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("zlib", "v1.4", b"zlib again"))

    def test_a_source_at_a_fixed_url_is_recorded_by_its_file(self):
        self.serve_spc({"bzip2": (None, b"bzip2")})
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows, [("bzip2", "none", "bzip2.tar.gz", "bumped")])
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("bzip2", "-", b"bzip2"))

    def test_a_branch_pin_stays_out_of_the_file(self):
        self.serve_spc({"ext-yaml": "local", "zlib": ("v1.4", b"zlib")})
        self.run_bumper(self.libraries)
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("zlib", "v1.4", b"zlib"))

    def test_a_git_source_outside_the_branch_pins_stops_the_probe(self):
        self.serve_spc({"libargon2": "git", "zlib": ("v1.4", b"zlib")}, recorded="kept\n")
        with self.assertRaises(SystemExit):
            self.run_bumper(self.libraries)
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), "kept\n")

    def test_a_file_name_with_a_path_stops_the_probe(self):
        self.serve_spc({"zlib": ("v1.4", b"zlib")})
        upstream_run_spc = upstream.run_spc

        def run_spc(directory, *arguments):
            upstream_run_spc(directory, *arguments)
            cache = directory / "downloads" / ".cache.json"
            cache.write_text(cache.read_text().replace('"zlib.tar.gz"', '"../../zlib.tar.gz"'))
        upstream.run_spc = run_spc
        with self.assertRaises(SystemExit):
            upstream.probe(self.tree / "sources.tar")

    def test_a_source_static_php_cli_no_longer_downloads_leaves_the_file_with_a_row(self):
        self.serve_spc({"zlib": ("v1.4", b"zlib")}, recorded=record("bzip2", "-", b"bz") + record("xz", "v5.8.4", b"xz")
                       + record("zlib", "v1.4", b"zlib"))
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows[1:], [("bzip2", "bzip2.tar.gz", "none", "removed"), ("xz", "v5.8.4", "none", "removed")])
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("zlib", "v1.4", b"zlib"))

    def test_a_malformed_answer_stops_the_run(self):
        (self.tree / upstream.LIBRARY_VERSIONS).write_text(record("zlib", "v1.3", b"zlib"))
        good = {"release": "v1.4", "file": "zlib.tar.gz", "sha256": TOOL_SHA}
        for name, change in (("zlib", {"release": None}), ("zlib", {"release": ""}), ("zlib", {"release": "v1.4 | 2"}),
                             ("zlib", {"release": "<b>"}), ("zlib", {"release": 14}), ("z lib", {}), ("z" * 65, {}),
                             ("zlib", {"release": "v" * 65}), ("zlib", {"file": "../../x"}), ("zlib", {"file": "a b"}),
                             ("zlib", {"sha256": "70" * 31}), ("zlib", {"sha256": "XY" * 32}), ("zlib", {"extra": "1"})):
            with self.subTest(name=name, change=change), self.assertRaises(SystemExit):
                upstream.libraries(upstream.Summary(), {name: good | change}, TOOL_SHA)
        for found in ([], None, "zlib", {"zlib": "v1.4"}):
            with self.subTest(found), self.assertRaises(SystemExit):
                upstream.libraries(upstream.Summary(), found, TOOL_SHA)
        for sources in (None, "70" * 31, "../" + TOOL_SHA):
            with self.subTest(sources), self.assertRaises(SystemExit):
                upstream.libraries(upstream.Summary(), {"zlib": good}, sources)
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("zlib", "v1.3", b"zlib"))

    def test_a_source_new_to_the_file_reads_none(self):
        self.serve_spc({"xz": ("v5.8.4", b"xz"), "zlib": ("v1.4", b"zlib")}, recorded=record("zlib", "v1.4", b"zlib"))
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows[0], ("xz", "none", "v5.8.4", "bumped"))
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("xz", "v5.8.4", b"xz") + record("zlib", "v1.4", b"zlib"))

    def serve_watcher(self, release, digest):
        self.indexes[upstream.WATCHER_RELEASES + release] = json.dumps({"assets": [
            {"name": "aarch64-pc-windows-msvc.tar", "digest": "sha256:" + "11" * 32},
            {"name": upstream.WATCHER_ASSET, "digest": digest}]})

    def test_a_watcher_release_reaches_the_windows_build(self):
        self.serve_spc({"watcher": ("9.9.9", b"w"), "zlib": ("v1.4", b"zlib")},
                       recorded=record("watcher", "0.14.5", b"w") + record("zlib", "v1.4", b"zlib"))
        self.serve_watcher("9.9.9", "sha256:" + TOOL_SHA)
        summary = self.run_bumper(self.libraries)
        self.assertEqual(summary.rows[0], ("watcher", "0.14.5", "9.9.9", "bumped"))
        windows = self.text(upstream.WINDOWS_BUILD)
        self.assertIn(f"/e-dant/watcher/releases/download/9.9.9/{upstream.WATCHER_ASSET}'", windows)
        self.assertEqual(upstream.read(upstream.WINDOWS_BUILD, upstream.WATCHER_PIN)[1], TOOL_SHA)

    def test_a_watcher_release_that_stays_leaves_the_windows_build_alone(self):
        before = self.text(upstream.WINDOWS_BUILD)
        for content in (b"w", b"w again"):
            with self.subTest(content):
                self.serve_spc({"watcher": ("0.14.5", content)}, recorded=record("watcher", "0.14.5", b"w"))
                # Without a served release, a request for it stops the run.
                self.run_bumper(self.libraries)
                self.assertEqual(self.text(upstream.WINDOWS_BUILD), before)

    def test_a_watcher_release_without_a_windows_digest_stops_the_run_before_any_write(self):
        before = self.text(upstream.WINDOWS_BUILD)
        for digest in (None, "sha256:short", "md5:" + TOOL_SHA):
            with self.subTest(digest):
                self.serve_spc({"watcher": ("9.9.9", b"w")}, recorded=record("watcher", "0.14.5", b"w"))
                self.serve_watcher("9.9.9", digest)
                with self.assertRaises(SystemExit):
                    self.run_bumper(self.libraries)
                self.assertEqual(self.text(upstream.WINDOWS_BUILD), before)
                self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), record("watcher", "0.14.5", b"w"))

    def test_the_library_lines_stay_sorted(self):
        self.serve_spc({"zlib": ("v1.4", b"z"), "curl": ("curl-8_23_0", b"c"), "libpng": ("v1.6.59", b"p")})
        self.run_bumper(self.libraries)
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS),
                         record("curl", "curl-8_23_0", b"c") + record("libpng", "v1.6.59", b"p") + record("zlib", "v1.4", b"z"))

    def serve_libaom(self, tags, prefix=upstream.GITILES_PREFIX):
        """Lists `tags`, each tag name with its gitiles entry, as libaom's tags."""
        url = upstream.read(upstream.BRANCH_PINS, upstream.LIBAOM_PIN)[0]
        self.indexes[f"{url}/+refs/tags?format=JSON"] = prefix + json.dumps(tags)

    def test_the_newest_libaom_release_tag_rewrites_its_tag_and_commit(self):
        before, current = self.text(upstream.BRANCH_PINS), " ".join(upstream.read(upstream.BRANCH_PINS, upstream.LIBAOM_PIN)[1:])
        self.serve_libaom({"v4.0.0": {"value": "3" * 40, "peeled": "4" * 40}, "v5.0.0-rc1": {"value": "5" * 40},
                           "v9": {"value": "6" * 40}, "3gpp-2021-10-15": {"value": "7" * 40}})
        summary = self.run_bumper(upstream.libaom)
        self.assertEqual(summary.rows, [("libaom", current.split()[0], "v4.0.0", "bumped")])
        self.assertEqual(self.text(upstream.BRANCH_PINS), before.replace(current, f"v4.0.0 {'4' * 40}"))
        # A lightweight tag names the commit itself.
        self.serve_libaom({"v4.1.0": {"value": "5" * 40}})
        self.run_bumper(upstream.libaom)
        self.assertEqual(self.text(upstream.BRANCH_PINS), before.replace(current, f"v4.1.0 {'5' * 40}"))

    def test_the_current_libaom_tag_writes_nothing(self):
        before = self.text(upstream.BRANCH_PINS)
        self.serve_libaom({"v3.15.2": {"value": "1" * 40}, "v3.15.3": {"value": "1" * 40, "peeled": "b" * 40}})
        summary = self.run_bumper(upstream.libaom)
        self.assertEqual(summary.rows, [("libaom", "v3.15.3", "v3.15.3", "current")])
        self.assertEqual(self.text(upstream.BRANCH_PINS), before)

    def test_a_malformed_libaom_answer_stops_the_run_before_any_write(self):
        before = self.text(upstream.BRANCH_PINS)
        for entry, prefix in (({"value": "1" * 40, "peeled": None}, upstream.GITILES_PREFIX),
                              ({"value": "ABC"}, upstream.GITILES_PREFIX), ({"peeled": "1" * 39}, upstream.GITILES_PREFIX),
                              ("1" * 40, upstream.GITILES_PREFIX), ({"value": "1" * 40}, "")):
            with self.subTest(entry=entry, prefix=prefix):
                self.serve_libaom({"v4.0.0": entry}, prefix)
                with self.assertRaises(SystemExit):
                    self.run_bumper(upstream.libaom)
                self.assertEqual(self.text(upstream.BRANCH_PINS), before)

    def run_bump(self, *moved, answers=None):
        """Runs the whole bump with each source of `moved` moving its pin. It returns the suite
        the bump names and what ran after the sources that start a release."""
        ran = self.ran = []

        def source(name):
            def step(summary, *values):
                ran.append(name)
                summary.row(name, "1", "2" if name in moved else "1", "bumped" if name in moved else "current")
            return step
        for name in (*CARRIED, "tools", "go_modules"):
            self.addCleanup(setattr, upstream, name, getattr(upstream, name))
            setattr(upstream, name, source(name))
        return upstream.bump(upstream.Summary(), {"pins": PINS, "libraries": {}} if answers is None else answers), ran[len(CARRIED):]

    OXIPNG_ASSETS = {"x86_64-unknown-linux-musl.tar.gz": "a1", "aarch64-unknown-linux-musl.tar.gz": "a2",
                     "aarch64-apple-darwin.tar.gz": "a3", "x86_64-pc-windows-msvc.zip": "a4"}

    def serve_oxipng(self, release, assets):
        """Lists `release` as oxipng's newest, with each of `assets` (a target's file, then a digest byte)."""
        self.indexes[f"{upstream.OXIPNG_API}/releases?per_page=100"] = json.dumps(
            [{"tag_name": tag, "draft": False, "prerelease": False} for tag in (f"v{release}", "v10.2.1", "v99.0.0")])
        self.indexes[f"{upstream.OXIPNG_API}/releases/tags/v{release}"] = json.dumps({"assets": [
            {"name": f"oxipng-{release}-{name}", "digest": "sha256:" + byte * 32} for name, byte in assets.items()]})

    def test_a_newer_oxipng_rewrites_its_release_and_each_digest(self):
        self.serve_oxipng("10.3.0", self.OXIPNG_ASSETS)
        summary = self.run_bumper(upstream.oxipng)
        self.assertEqual(summary.rows, [("oxipng", "10.2.1", "10.3.0", "bumped")])
        self.assertEqual(summary.notes, ["MAJOR oxipng 99.0.0 is out, outside the 10 line"])
        pins = self.text(upstream.OXIPNG_PINS)
        self.assertIn("\nrelease 10.3.0\n", pins)
        for name, byte in self.OXIPNG_ASSETS.items():
            target, suffix = name.split(".", 1)
            self.assertIn(f"\n{target} .{suffix} {byte * 32}\n", pins)

    def test_an_oxipng_release_missing_an_asset_stops_the_run_before_the_pin_file(self):
        before = self.text(upstream.OXIPNG_PINS)
        self.serve_oxipng("10.3.0", dict(list(self.OXIPNG_ASSETS.items())[:-1]))
        with self.assertRaises(SystemExit):
            self.run_bumper(upstream.oxipng)
        self.assertEqual(self.text(upstream.OXIPNG_PINS), before)

    def test_each_pin_the_executables_carry_brings_the_tools_and_modules_along(self):
        for name in CARRIED:
            with self.subTest(name):
                self.assertEqual(self.run_bump(name)[1], ["tools", "go_modules"])

    def test_tools_and_modules_stay_when_no_carried_pin_moved(self):
        self.assertEqual(self.run_bump()[1], [])

    def test_the_libraries_moving_alone_take_the_gate_suite(self):
        for moved in (("libraries",), ("sqlite",), ("libaom",), ("oxipng",), ("sqlite", "libraries")):
            with self.subTest(moved):
                self.assertEqual(self.run_bump(*moved), ("gate", ["tools", "go_modules"]))

    def test_any_other_pin_moving_takes_the_full_suite(self):
        for name in ("php", "composer", "frankenphp", "go", "ca_bundle"):
            with self.subTest(name):
                self.assertEqual(self.run_bump(name, "libraries")[0], "full")

    def test_a_probe_that_downloaded_on_other_pins_stops_the_run_before_the_record(self):
        for change in ({"spc": "0" * 40}, {"php": "8.5.99"}, {"extra": "1"}):
            with self.subTest(change), self.assertRaises(SystemExit):
                self.run_bump(answers={"pins": PINS | change, "libraries": {}})
            self.assertNotIn("libraries", self.ran)
        for answers in ([], "zlib", {"libraries": {}}):
            with self.subTest(answers), self.assertRaises(SystemExit):
                self.run_bump(answers=answers)

    def test_the_suite_reaches_the_output_file(self):
        output = self.tree / "output"
        output.write_text("earlier=1\n")
        self.addCleanup(setattr, upstream, "bump", upstream.bump)
        answers = self.tree / "answers.json"
        answers.write_text('{"libraries": {}}')
        given = []
        upstream.bump = lambda summary, answers: given.append(answers) or "gate"
        arguments = ["upstream.py", "--answers", str(answers), "--output", str(output)]
        with mock.patch.object(sys, "argv", arguments), contextlib.redirect_stdout(io.StringIO()):
            upstream.main()
        self.assertEqual(output.read_text(), "earlier=1\nsuite=gate\n")
        self.assertEqual(given, [{"libraries": {}}])

    def test_the_probe_prints_the_answers_and_moves_no_record(self):
        self.serve_spc({"zlib": ("v1.4", b"zlib")}, recorded="kept\n")
        self.addCleanup(setattr, upstream, "bump", upstream.bump)
        upstream.bump = lambda summary, answers: self.fail("the probe bumped")
        printed = io.StringIO()
        archive = self.tree / "sources.tar"
        with mock.patch.object(sys, "argv", ["upstream.py", "--probe"]), mock.patch.dict(os.environ, {"SOURCES_ARCHIVE": str(archive)}), \
                contextlib.redirect_stdout(printed):
            upstream.main()
        answers = json.loads(printed.getvalue())
        self.assertEqual(answers, {"pins": PINS, "libraries": {
            "zlib": {"release": "v1.4", "file": "zlib.tar.gz", "sha256": hashlib.sha256(b"zlib").hexdigest()}},
            "sources": hashlib.sha256(archive.read_bytes()).hexdigest()})
        self.assertEqual(printed.getvalue().count("\n"), 1)
        self.assertEqual(self.text(upstream.LIBRARY_VERSIONS), "kept\n")

    def test_the_probe_downloads_on_the_pins_it_picked(self):
        self.serve_spc({"zlib": ("v1.4", b"zlib")})

        upstream.php = lambda summary: upstream.rewrite(upstream.BUILDER_INPUTS, upstream.PHP_PIN, "8.5.99")
        answers = upstream.probe(self.tree / "sources.tar")
        self.assertEqual(self.spc_calls[0][1], "--with-php=8.5.99")
        self.assertEqual(answers["pins"], PINS | {"php": "8.5.99"})

    def test_a_bump_without_the_answers_is_refused(self):
        with mock.patch.object(sys, "argv", ["upstream.py"]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                upstream.main()


def build_script(case, name):
    """build/release/NAME.py as a module. Its own imports find build/release/ on sys.path."""
    sys.path.insert(0, str(ROOT / "build" / "release"))
    case.addCleanup(sys.path.remove, str(ROOT / "build" / "release"))
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "build" / "release" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NextVersion(unittest.TestCase):
    def setUp(self):
        self.module = build_script(self, "next-version")

    def test_a_prerelease_raises_its_prerelease_number(self):
        self.assertEqual(self.module.next_version(["0.9.0", "1.0.0-alpha1", "1.0.0-alpha2"]), "1.0.0-alpha3")

    def test_a_stable_release_raises_its_patch(self):
        self.assertEqual(self.module.next_version(["1.0.0-rc2", "1.0.0", "0.9.0"]), "1.0.1")

    def test_a_prerelease_number_past_nine_counts_on(self):
        self.assertEqual(self.module.next_version(["1.0.0-beta9", "1.0.0-beta10"]), "1.0.0-beta11")

    def test_a_bump_builds_on_the_highest_tag(self):
        self.assertEqual(self.module.highest(["1.0.0-rc9", "1.0.0-rc10", "0.9.0"]), "1.0.0-rc10")

    def test_a_named_version_above_every_tag_is_taken(self):
        self.assertEqual(self.module.named_version("1.0.0-beta1", ["0.9.0", "1.0.0-alpha11"]), "1.0.0-beta1")

    def test_a_named_version_at_or_below_a_tag_stops_the_run(self):
        for version in ("1.0.0-alpha11", "1.0.0-alpha2", "0.9.1"):
            with self.subTest(version), self.assertRaises(SystemExit):
                self.module.named_version(version, ["0.9.0", "1.0.0-alpha11"])

    def test_a_named_version_no_tag_run_would_publish_stops_the_run(self):
        for version in ("v1.0.0", "1.0", "1.0.0-ALPHA12", "1.0.0-dev", "1.0.0-alpha", "1.0.0 "):
            with self.subTest(version), self.assertRaises(SystemExit):
                self.module.named_version(version, ["0.9.0"])


class PinDocs(unittest.TestCase):
    def setUp(self):
        self.module = build_script(self, "pin-docs")
        self.guide = (ROOT / self.module.GUIDE).read_text()

    def test_every_line_naming_the_version_takes_the_new_one(self):
        current = re.search(self.module.PIN, self.guide, re.MULTILINE)[1]
        pinned = self.module.pin(self.guide, "9.8.7")
        self.assertNotIn(current, pinned)
        for line in ("drupack-build:9.8.7", "build.yml@9.8.7", "ref: 9.8.7", "version: 9.8.7"):
            self.assertIn(line, pinned)
        self.assertEqual(pinned.count("9.8.7"), self.guide.count(current))

    def test_a_guide_without_the_workflow_ref_stops_the_run(self):
        with self.assertRaises(SystemExit):
            self.module.pin("no pin here\n", "9.8.7")


class ReleaseNode(unittest.TestCase):
    def setUp(self):
        self.module = build_script(self, "release-node")

    def test_the_highest_tag_missing_from_packagist_is_named(self):
        self.assertEqual(self.module.unlisted(["1.0.0-alpha5", "1.0.0-alpha10", "0.9.0"], ["0.9.0", "1.0.0-alpha5"]),
                         "1.0.0-alpha10")

    def test_a_listed_highest_tag_names_nothing(self):
        self.assertIsNone(self.module.unlisted(["1.0.0-alpha5", "1.0.0-alpha6"], ["1.0.0-alpha6", "1.0.0-alpha5"]))

    def test_an_older_tag_without_a_node_names_nothing(self):
        self.assertIsNone(self.module.unlisted(["1.0.0-alpha5", "1.0.0-alpha6"], ["1.0.0-alpha6"]))

    def test_the_notes_start_at_the_release_before_the_tag(self):
        tags = ["1.0.0-beta9", "1.0.0-beta10", "1.0.0-beta11", "0.9.0"]
        self.assertEqual(self.module.previous(tags, "1.0.0-beta10"), "1.0.0-beta9")
        self.assertEqual(self.module.previous(tags, "1.0.0-beta11"), "1.0.0-beta10")

    def test_the_notes_credit_nod__in_place_of_nod_bot(self):
        notes = "<h3>Contributors (1)</h3>\n<p>BOT</p>\n<h3>Changelog</h3>\n"
        self.assertEqual(self.module.credited(notes.replace("BOT", self.module.BOT)),
                         notes.replace("BOT", self.module.OWNER))

    def test_the_notes_credit_nod__once(self):
        other = '<a href="https://www.drupal.org/u/someone">someone</a>'
        names = ", ".join([self.module.BOT, other, self.module.OWNER])
        self.assertEqual(self.module.credited(f"<h3>Contributors (3)</h3>\n<p>{names}</p>\n"),
                         f"<h3>Contributors (2)</h3>\n<p>{self.module.OWNER}, {other}</p>\n")

    def test_the_notes_keep_an_empty_contributor_list(self):
        notes = "<h3>Contributors (0)</h3>\n<p></p>\n<h3>Changelog</h3>\n"
        self.assertEqual(self.module.credited(notes), notes)

    def test_the_form_entry_names_the_release_types_the_notes_hold(self):
        entry = self.module.form_entry("1.0.0", "<h4>Bug</h4>\n<ul></ul>\n<h4>Task</h4>\n")
        self.assertIn("Release type: Bug fixes.", entry)
        self.assertIn(self.module.FORM, entry)
        self.assertIn("```html\n<h4>Bug</h4>", entry)

    def test_a_commit_body_gives_its_bumped_rows(self):
        summary = upstream.Summary()
        summary.row("PHP", "8.5.12", "8.5.13", "bumped")
        summary.row("Composer", "2.11.2", "2.11.2", "current")
        summary.row("Go modules", "1.27", "1.28", "waits for that Go")
        summary.row("static-php-cli", "5e913373a08c", "0a1b2c3d4e5f", "bumped")
        summary.notes.append("MAJOR PHP 9.0.0 is out, outside the 8.5 line")
        body = summary.render()
        self.assertEqual(upstream.bumped(body),
                         [("PHP", "8.5.12", "8.5.13"), ("static-php-cli", "5e913373a08c", "0a1b2c3d4e5f")])

    PHP_LINE = {"8.5.13": {"tags": ["security"]}, "8.5.12": {"tags": []}, "8.5.11": {"tags": ["security"]},
                "8.5.10": {"tags": ["security"]}}
    CURL = ("curl", "curl-8_17_0", "curl-8_18_0")
    UNCHECKED_OSV = ("Security fixes unchecked: OSV.dev did not answer", [])

    def remote(self, php=PHP_LINE, batch=None, records=None, release=None):
        """Stands in for php.net, OSV.dev and GitHub's releases, and records each request. RECORDS holds
        OSV.dev's answer per id asked. An answer that is an exception is raised."""
        self.asked = []

        def fetch(url, data=None):
            self.asked.append((url, data and json.loads(data)))
            if url.startswith(upstream.PHP_RELEASES):
                answer = php
            elif url == self.module.OSV_BATCH:
                answer = batch
            elif "/releases/tags/" in url:
                answer = release
            else:
                answer = records[url.removeprefix(self.module.OSV_RECORD)]
            if isinstance(answer, Exception):
                raise answer
            return json.dumps(answer)
        self.module.fetch = fetch

    def test_the_notes_list_each_move_escaped(self):
        self.remote(batch={"results": [{}, {}]})
        rows = [("CA bundle", "2026-08-13", "2026-11-05"), ("curl", "<b>", "2&3_[x]")]
        self.assertEqual(self.module.sections(rows, self.module.html_section),
                         "<h3>Upgraded packages</h3>\n<ul>\n<li>CA bundle 2026-08-13 to 2026-11-05</li>\n"
                         "<li>curl &lt;b&gt; to 2&amp;3_[x]</li>\n</ul>\n")
        self.assertEqual(self.module.sections(rows, self.module.markdown_section),
                         "## Upgraded packages\n\n- CA bundle 2026-08-13 to 2026-11-05\n- curl &lt;b&gt; to 2&amp;3\\_\\[x\\]\n\n")

    def test_a_tag_without_a_move_gets_no_heading(self):
        self.assertEqual(self.module.sections([], self.module.html_section), "")
        self.assertEqual(self.module.sections([], self.module.markdown_section), "")

    def test_a_php_move_lists_each_security_release_it_crosses(self):
        self.remote()
        self.assertEqual(self.module.security_fixes([("PHP", "8.5.10", "8.5.13")]),
                         [("PHP 8.5.10 to 8.5.13", [("8.5.11", "https://www.php.net/ChangeLog-8.php#8.5.11"),
                                                     ("8.5.13", "https://www.php.net/ChangeLog-8.php#8.5.13")])])
        self.assertEqual(self.asked, [("https://www.php.net/releases/index.php?json&version=8.5&max=-1", None)])

    def test_a_php_move_past_no_security_release_gets_no_section(self):
        self.remote()
        rows = [("PHP", "8.5.11", "8.5.12")]
        self.assertEqual(self.module.security_fixes(rows), [])
        self.assertNotIn("Security fixes", self.module.sections(rows, self.module.markdown_section))

    def test_a_php_net_that_fails_or_lists_no_target_leaves_the_fixes_unchecked(self):
        unchecked = [("Security fixes unchecked: php.net did not answer", [])]
        for answer in (urllib.error.URLError("timed out"), http.client.IncompleteRead(b""), "not a list",
                       {"8.5.12": {"tags": []}}, {"8.5.13": {"tags": "security"}}, {"9.0.0": {"tags": []}}):
            with self.subTest(answer=answer):
                self.remote(php=answer)
                self.assertEqual(self.module.security_fixes([("PHP", "8.5.12", "8.5.13")]), unchecked)

    def gated(self, rows, days, **remote):
        """gate's output for a commit that moved ROWS, where the highest tag was released DAYS ago."""
        published = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.remote(**{"release": {"published_at": published}, **remote})
        summary = upstream.Summary()
        for row in rows:
            summary.row(*row, "bumped")
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(repo)
        identity = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@a", "GIT_COMMITTER_NAME": "a",
                    "GIT_COMMITTER_EMAIL": "a@a"}
        for command in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "bump", "-m", summary.render()],
                        ["tag", "1.0.0-rc9"], ["tag", "1.0.0-rc10"]):
            subprocess.run(["git", *command], check=True, env=identity)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_API": "https://api.github.com/repos/o/r"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.module.gate("HEAD")
        self.assertIn(("https://api.github.com/repos/o/r/releases/tags/1.0.0-rc10", None), self.asked)
        return out.getvalue()

    def test_a_fix_and_a_release_a_week_old_skip_the_approval(self):
        for days in (8, 7):
            with self.subTest(days=days):
                self.assertEqual(self.gated([("PHP", "8.5.10", "8.5.13")], days), "auto=true\n")

    def test_a_fix_and_a_recent_release_wait_for_the_approval(self):
        self.assertEqual(self.gated([("PHP", "8.5.10", "8.5.13")], 6), "auto=false\n")

    def test_a_bump_with_no_fix_or_only_unchecked_sources_waits_for_the_approval(self):
        for rows, remote in (([("PHP", "8.5.11", "8.5.12")], {}), ([], {}),
                             ([("PHP", "8.5.10", "8.5.13")], {"php": urllib.error.URLError("timed out")})):
            with self.subTest(rows=rows, remote=remote):
                self.assertEqual(self.gated(rows, 30, **remote), "auto=false\n")

    def test_a_fix_beside_an_unchecked_source_skips_the_approval(self):
        rows = [("PHP", "8.5.10", "8.5.13"), self.CURL]
        self.assertEqual(self.gated(rows, 30, batch=urllib.error.URLError("timed out")), "auto=true\n")

    def test_a_tag_with_no_github_release_stops_the_check(self):
        missing = urllib.error.HTTPError("https://api.github.com/", 404, "Not Found", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            self.gated([("PHP", "8.5.10", "8.5.13")], 30, release=missing)

    def test_both_notes_carry_the_same_security_links(self):
        self.remote()
        rows = [("PHP", "8.5.12", "8.5.13")]
        html = self.module.sections(rows, self.module.html_section)
        markdown = self.module.sections(rows, self.module.markdown_section)
        self.assertIn('<h3>Security fixes</h3>\n<ul>\n<li>PHP 8.5.12 to 8.5.13: '
                      '<a href="https://www.php.net/ChangeLog-8.php#8.5.13">8.5.13</a></li>\n</ul>\n', html)
        self.assertIn("## Security fixes\n\n- PHP 8.5.12 to 8.5.13: "
                      "[8.5.13](https://www.php.net/ChangeLog-8.php#8.5.13)\n\n", markdown)

    @staticmethod
    def fixed(vuln, *aliases):
        """An OSV.dev record of VULN."""
        return {"id": vuln, "aliases": list(aliases)}

    def test_an_osv_fix_is_listed_by_its_cve_and_linked_to_its_record(self):
        self.remote(batch={"results": [{"vulns": [{"id": "CURL-CVE-2025-1"}, {"id": "CURL-CVE-2025-2"}]},
                                       {"vulns": [{"id": "CURL-CVE-2025-2"}]}]},
                    records={"CURL-CVE-2025-1": self.fixed("CURL-CVE-2025-1", "CVE-2025-1"),
                             "CURL-CVE-2025-2": self.fixed("CURL-CVE-2025-2")})
        self.assertEqual(self.module.security_fixes([self.CURL]),
                         [("curl curl-8_17_0 to curl-8_18_0", [("CVE-2025-1", "https://osv.dev/vulnerability/CURL-CVE-2025-1")])])
        (url, sent), *_ = self.asked
        self.assertEqual(url, "https://api.osv.dev/v1/querybatch")
        self.assertEqual(sent, {"queries": [
            {"package": {"ecosystem": "GIT", "name": "https://github.com/curl/curl"}, "version": "curl-8_17_0"},
            {"package": {"ecosystem": "GIT", "name": "https://github.com/curl/curl"}, "version": "curl-8_18_0"}]})

    def test_records_of_one_advisory_give_one_entry_and_an_advisory_still_open_gives_none(self):
        self.remote(batch={"results": [{"vulns": [{"id": "GHSA-aaaa"}, {"id": "CVE-2025-3"}, {"id": "GHSA-bbbb"},
                                                  {"id": "GHSA-cccc"}, {"id": "GHSA-dddd"}, {"id": "GO-2025-1"},
                                                  {"id": "GHSA-eeee"}]},
                                       {"vulns": [{"id": "CVE-2025-4"}, {"id": "GO-2025-2"}]}]},
                    records={"GHSA-aaaa": self.fixed("GHSA-aaaa", "CVE-2025-3"), "CVE-2025-3": self.fixed("CVE-2025-3", "GHSA-aaaa"),
                             "GHSA-bbbb": self.fixed("GHSA-bbbb", "CVE-2025-4"), "CVE-2025-4": self.fixed("CVE-2025-4"),
                             "GHSA-cccc": {"id": "GHSA-cccc", "withdrawn": "2026-01-01"},
                             "GHSA-dddd": self.fixed("GHSA-dddd", "GO-2025-1"), "GO-2025-1": self.fixed("GO-2025-1", "GHSA-dddd"),
                             "GHSA-eeee": self.fixed("GHSA-eeee", "CVE-2025-5"), "GO-2025-2": self.fixed("GO-2025-2", "CVE-2025-5")})
        self.assertEqual(self.module.security_fixes([self.CURL]),
                         [("curl curl-8_17_0 to curl-8_18_0", [("CVE-2025-3", "https://osv.dev/vulnerability/CVE-2025-3"),
                                                               ("GHSA-dddd", "https://osv.dev/vulnerability/GHSA-dddd")])])

    def test_osv_finding_nothing_gives_no_section(self):
        self.remote(batch={"results": [{}, {"vulns": []}]})
        self.assertEqual(self.module.sections([self.CURL], self.module.html_section).count("<h3>"), 1)

    def test_each_row_queries_its_package_under_its_tag(self):
        self.remote(batch={"results": [{}, {}, {}, {}]})
        self.module.security_fixes([("golang.org/x/crypto", "v0.57.0", "v0.59.0"), ("ldap", "2.7.1", "2.7.2"),
                                    ("golang.org/x/sys", "none", "v0.50.0"), ("CA bundle", "2026-08-13", "2026-11-05")])
        (_, sent), = self.asked
        self.assertEqual([(query["package"]["ecosystem"], query["package"]["name"], query["version"]) for query in sent["queries"]],
                         [("Go", "golang.org/x/crypto", "v0.57.0"), ("Go", "golang.org/x/crypto", "v0.59.0"),
                          ("GIT", "https://git.openldap.org/openldap/openldap", "OPENLDAP_REL_ENG_2_7_1"),
                          ("GIT", "https://git.openldap.org/openldap/openldap", "OPENLDAP_REL_ENG_2_7_2")])

    def test_an_osv_that_fails_leaves_its_rows_unchecked_and_keeps_the_php_list(self):
        php = ("PHP 8.5.12 to 8.5.13", [("8.5.13", "https://www.php.net/ChangeLog-8.php#8.5.13")])
        fixed = {"results": [{"vulns": [{"id": "CVE-2025-5"}]}, {}]}
        for batch, records in ((urllib.error.URLError("refused"), None), (RecursionError(), None), ("not an object", None),
                               ({"results": [{}]}, None), ({"results": [{"next_page_token": "2"}, {}]}, None),
                               ({"results": [{}, {"error": "lookup failed"}]}, None),
                               ({"results": [{"vulns": [{"id": "../admin"}]}, {}]}, None),
                               (fixed, {"CVE-2025-5": {"id": "CVE-2025-6"}}),
                               (fixed, {"CVE-2025-5": {"id": "CVE-2025-5", "aliases": "CVE-2025-6"}})):
            with self.subTest(batch=batch, records=records):
                self.remote(batch=batch, records=records)
                self.assertEqual(self.module.security_fixes([("PHP", "8.5.12", "8.5.13"), self.CURL]), [php, self.UNCHECKED_OSV])

    def test_a_row_with_no_map_line_stops_the_notes(self):
        for source in ("libnew", "gocloud.dev"):
            with self.subTest(source=source), self.assertRaises(KeyError):
                self.module.security_fixes([(source, "1.0", "1.1")])

    def unmapped(self, packages):
        """Each row name upstream.py writes that PACKAGES has no line for."""
        self.module.OSV_PACKAGES = packages
        calls = (node for node in ast.walk(ast.parse((ROOT / "build/release/upstream.py").read_text()))
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("row", "moves"))
        written = {call.args[0].value for call in calls if isinstance(call.args[0], ast.Constant)}
        artifacts = {line.split()[0] for line in (ROOT / upstream.LIBRARY_VERSIONS).read_text().splitlines()}
        return (written | {name for name, _, _ in upstream.GO_TOOLS} | artifacts) - set(self.module.osv_packages())

    def test_every_row_upstream_py_writes_has_a_map_line(self):
        packages = self.module.OSV_PACKAGES
        self.assertEqual(self.unmapped(packages), set())
        copy = Path(tempfile.mkdtemp()) / "osv-packages.txt"
        self.addCleanup(shutil.rmtree, copy.parent)
        copy.write_text("".join(line for line in packages.read_text().splitlines(True) if not line.startswith("curl:")))
        self.assertEqual(self.unmapped(copy), {"curl"})

    FIRST_STEP = """<form id="search-block-form"><input type="text" name="search_block_form" value=""></form>
        <textarea name="stray">outside any form</textarea>
        <form id="project-release-node-form" action="/node/add/project-release/3624016">
        <select name="field_release_vcs_label[und][0][value]"><option value="" selected></option>
        <option value="1.0.0-beta20">1.0.0-beta20</option></select>
        <input type="hidden" name="form_build_id" value="build-1"><input type="hidden" name="form_token" value="token">
        <input type="submit" name="op" value="Next"></form>"""
    SECOND_STEP = """<form id="project-release-node-form" action="/node/add/project-release/3624016">
        <input type="hidden" name="form_build_id" value="build-2"><input type="hidden" name="form_token" value="token">
        <textarea name="body[und][0][value]"></textarea>
        <input type="text" name="field_release_short_description[und][0][value]" value="">
        <input type="checkbox" name="taxonomy_vocabulary_7[und][100]" value="100">
        <input type="checkbox" name="taxonomy_vocabulary_7[und][99]" value="99">
        <input type="checkbox" name="taxonomy_vocabulary_7[und][98]" value="98">
        <input type="submit" name="op" value="Save"><input type="submit" name="op" value="Preview"></form>"""

    def drupal_org(self, *pages):
        """Stands in for drupal.org: answers each request with the next of PAGES and records what was sent."""
        answers, self.requests = list(pages), []

        def as_nod_bot(url, sent=None):
            self.requests.append((url, sent))
            return answers.pop(0)
        self.module.as_nod_bot = as_nod_bot

    def post(self, tag, notes):
        stdin = sys.stdin
        self.addCleanup(setattr, sys, "stdin", stdin)
        sys.stdin = io.StringIO(notes)
        with contextlib.redirect_stdout(io.StringIO()):
            self.module.post(tag)

    def test_a_post_picks_the_tag_then_saves_the_notes_and_the_release_types(self):
        self.drupal_org(self.FIRST_STEP, self.SECOND_STEP, "<h1>drupack 1.0.0-beta20</h1>", "the release page")
        self.post("1.0.0-beta20", self.module.PLACEHOLDER + "<h4>Bug</h4>\n<ul><li>fix</li></ul>\n")
        (_, read), (_, picked), (_, saved), (proof, _) = self.requests
        self.assertIsNone(read)
        self.assertEqual(picked, {"field_release_vcs_label[und][0][value]": "1.0.0-beta20", "form_build_id": "build-1",
                                  "form_token": "token", "op": "Next"})
        self.assertEqual(saved, {"form_build_id": "build-2", "form_token": "token",
                                 "body[und][0][value]": "<h4>Bug</h4>\n<ul><li>fix</li></ul>\n",
                                 "field_release_short_description[und][0][value]": "",
                                 "taxonomy_vocabulary_7[und][99]": 99, "op": "Save"})
        self.assertEqual(proof, "https://www.drupal.org/project/drupack/releases/1.0.0-beta20")

    def test_a_tag_the_form_no_longer_offers_is_read_back_and_not_posted(self):
        self.drupal_org(self.FIRST_STEP, "the release page")
        self.post("1.0.0-beta19", "<h4>Bug</h4>\n")
        self.assertEqual([sent for _, sent in self.requests], [None, None])
        self.assertEqual(self.requests[1][0], "https://www.drupal.org/project/drupack/releases/1.0.0-beta19")

    def test_a_form_drupal_refuses_stops_the_run_with_its_reason(self):
        refusal = '<div class="messages error"><h2>Error message</h2> The tag <em>1.0.0-beta20</em> is taken.</div>'
        self.drupal_org(self.FIRST_STEP, self.SECOND_STEP, refusal + self.SECOND_STEP)
        with self.assertRaises(SystemExit) as stopped:
            self.post("1.0.0-beta20", "<h4>Task</h4>\n")
        self.assertEqual(str(stopped.exception), "drupal.org refused the form: Error message The tag 1.0.0-beta20 is taken.")
        self.assertEqual(len(self.requests), 3)


class Download(unittest.TestCase):
    def test_a_redirect_leaves_the_github_token_behind(self):
        opened = []

        def urlopen(request, timeout):
            opened.append(request)
            return io.BytesIO(b"body")

        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "runner-token"}), \
                mock.patch.object(urllib.request, "urlopen", urlopen):
            self.assertEqual(upstream.download("https://api.github.com/repos/acme/tool"), b"body")
        self.assertEqual(opened[0].get_header("Authorization"), "Bearer runner-token")
        redirected = urllib.request.HTTPRedirectHandler().redirect_request(
            opened[0], None, 302, "Found", {}, "https://downloads.example/tool")
        self.assertIsNone(redirected.get_header("Authorization"))

    def test_a_post_sends_its_body_and_no_token_outside_github(self):
        opened = []

        def urlopen(request, timeout):
            opened.append(request)
            return io.BytesIO(b"{}")

        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "runner-token"}), \
                mock.patch.object(urllib.request, "urlopen", urlopen):
            self.assertEqual(upstream.fetch("https://api.osv.dev/v1/querybatch", b'{"queries": []}'), "{}")
        self.assertEqual((opened[0].get_method(), opened[0].data), ("POST", b'{"queries": []}'))
        self.assertIsNone(opened[0].get_header("Authorization"))


class GoPins(unittest.TestCase):
    def test_every_go_pin_names_one_version(self):
        pins = {path: upstream.read(path, upstream.GO_LINE) for path in upstream.GO_MODS}
        pins[upstream.RELEASE_WORKFLOW] = upstream.read(upstream.RELEASE_WORKFLOW, upstream.GO_PIN)
        pins[upstream.DOCKERFILE] = upstream.read(upstream.DOCKERFILE, upstream.GO_IMAGE_PIN)[0]
        self.assertEqual(len(set(pins.values())), 1, pins)


class Pack(unittest.TestCase):
    def test_two_packs_of_one_folder_give_one_sha256_without_branch_pins(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "downloads"
            folder.mkdir()
            (folder / "zlib-1.3.tar.gz").write_bytes(b"zlib")
            cache = {"zlib": {"source": {"cache_type": "archive", "filename": "zlib-1.3.tar.gz", "time": 1}, "binary": None},
                     "libaom": {"source": {"cache_type": "local", "dirname": scratch, "time": 1}, "binary": None}}
            (folder / ".cache.json").write_text(json.dumps(cache))
            first = upstream.pack(folder, Path(scratch) / "first.tar")
            os.utime(folder / "zlib-1.3.tar.gz", (12345, 12345))
            self.assertEqual(upstream.pack(folder, Path(scratch) / "second.tar"), first)
            with tarfile.open(Path(scratch) / "second.tar") as tar:
                self.assertEqual(tar.getnames(), [".cache.json", "zlib-1.3.tar.gz"])
                self.assertNotIn(scratch, tar.extractfile(".cache.json").read().decode())


if __name__ == "__main__":
    unittest.main()
