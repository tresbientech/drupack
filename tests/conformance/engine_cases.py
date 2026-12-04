"""The engine executable serves a Drupal project folder as is and runs its Drush.

The project is a copy of the site's own application. Its settings name a copy of
the seed database outside the folder, so every write Drupal makes inside the
folder lands in its public files directory. `export` alone adds `html` beside the
docroot, which its case removes.
"""

import concurrent.futures
import gzip
import hashlib
import http.client
import json
import os
import shlex
import shutil
import signal
import ssl
import stat
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import harness
import version_cases
from mercure_cases import HUB, TOPIC, Stream, token
from tls_cases import trusted_environment, write_root

SETTINGS = """<?php
$databases['default']['default'] = [
  'driver' => 'sqlite',
  'database' => {database},
  'namespace' => 'Drupal\\\\sqlite\\\\Driver\\\\Database\\\\sqlite',
  'autoload' => 'core/modules/sqlite/src/Driver/Database/sqlite/',
];
$settings['hash_salt'] = 'engine-executable-case';
"""

USAGE = ("Usage: {engine} php [-d KEY[=VALUE]]... SCRIPT [ARGUMENTS]\n"
         "       {engine} php [-d KEY[=VALUE]]... -r CODE [ARGUMENTS]")
# PHP code that prints memory_limit, then the memory_limit and PHP_INI_SCAN_DIR a PHP it
# starts through the runtime reads. proc_open takes an argument list, so no shell rewrites
# the code: Windows' escapeshellarg turns each double quote into a space.
CHILD_SETTINGS = ("echo ini_get('memory_limit'), \"\\n\";"
                  " $child = proc_open([getenv('DRUPACK_RUNTIME_BINARY'), 'php', '-r',"
                  " 'echo ini_get(\"memory_limit\"), \"\\n\", var_export(getenv(\"PHP_INI_SCAN_DIR\"), true);'],"
                  " [1 => ['pipe', 'w']], $pipes);"
                  " echo stream_get_contents($pipes[1]); proc_close($child);")

PHP_MARKER_OUTPUT = "guard-probe-executed"
PHP_MARKER = f"<?php echo '{PHP_MARKER_OUTPUT}';"
TEXT_MARKER = "guard-probe-served"
SVG_MARKER = b'<svg xmlns="http://www.w3.org/2000/svg"><title>guard-probe-svgz</title></svg>'
# The settings docs/run-as-a-service.md gives a project, and a page that prints what Drupal's
# own middleware makes of the request under them.
PROXY_SETTINGS = """
$proxies = getenv('DRUPACK_RUNTIME_TRUSTED_PROXIES');
if ($proxies !== false) {
  $settings['reverse_proxy'] = TRUE;
  $settings['reverse_proxy_addresses'] = explode(',', $proxies);
  $settings['reverse_proxy_trusted_headers'] = \\Symfony\\Component\\HttpFoundation\\Request::HEADER_X_FORWARDED_FOR
    | \\Symfony\\Component\\HttpFoundation\\Request::HEADER_X_FORWARDED_PROTO;
}
if (isset($_GET['drupack-proxy-case'])) {
  $request = \\Symfony\\Component\\HttpFoundation\\Request::createFromGlobals();
  \\Drupal\\Core\\StackMiddleware\\ReverseProxyMiddleware::setSettingsOnRequest($request, new \\Drupal\\Core\\Site\\Settings($settings));
  echo $request->getClientIp(), ' ', $request->getScheme();
  exit;
}
"""


BUILDER = Path(__file__).resolve().parents[2] / "runtime" / "builder"
# Runs each image tool by bare name with the command line of its processor in
# imageapi_optimize_binaries, which a site points at the tool: optipng's for oxipng.
# It prints per tool the PATH entry that holds it, the exit status, and whether the
# file shrank with every decoded pixel kept.
IMAGE_TOOLS_PROBE = r"""
$dir = sys_get_temp_dir() . '/drupack-image-tools-' . getmypid();
mkdir($dir);
$image = imagecreatetruecolor(64, 64);
for ($x = 0; $x < 64; $x++) for ($y = 0; $y < 64; $y++) imagesetpixel($image, $x, $y, imagecolorallocate($image, $x * 4, $y * 4, 128));
imagepng($image, "$dir/in.png", 0);
copy("$dir/in.png", "$dir/out.png");
imagejpeg($image, "$dir/in.jpg", 80);
$pixels = function ($file) {
    $decoded = imagecreatefromstring(file_get_contents($file));
    imagepalettetotruecolor($decoded);
    $all = '';
    for ($x = 0; $x < 64; $x++) for ($y = 0; $y < 64; $y++) $all .= imagecolorat($decoded, $x, $y) . ',';
    return $all;
};
$commands = [
    'oxipng' => ['png', 'oxipng --quiet -o5 ' . escapeshellarg("$dir/out.png")],
    'jpegtran' => ['jpg', escapeshellarg('jpegtran') . ' -copy none -optimize -progressive ' . escapeshellarg("$dir/in.jpg") . ' > ' . escapeshellarg("$dir/out.jpg")],
];
$report = [];
foreach ($commands as $tool => [$type, $command]) {
    foreach (explode(PATH_SEPARATOR, getenv('PATH')) as $path) if (is_file($path . '/' . $tool . (PHP_OS_FAMILY === 'Windows' ? '.exe' : ''))) break;
    exec($command, $output, $status);
    clearstatcache();
    $report[$tool] = ['dir' => basename($path), 'status' => $status, 'smaller' => filesize("$dir/out.$type") < filesize("$dir/in.$type"), 'same' => $pixels("$dir/out.$type") === $pixels("$dir/in.$type")];
}
echo json_encode($report);
array_map('unlink', glob("$dir/*"));
rmdir($dir);
"""


class EngineExecutable(harness.ConformanceCase):
    PLATFORMS = (harness.LINUX, harness.MACOS, harness.WINDOWS)
    ENGINE = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.engine = harness.engine_executable()
        harness.fresh_dir(cls.class_dir)
        cls.project = cls.class_dir / "project"
        shutil.copytree(cls.site_application(), cls.project, symlinks=True)
        cls.docroot = cls.project / harness.SITE["docroot"]
        cls.files = cls.docroot / "sites" / "default" / "files"
        # A release build of the application may carry an empty files directory already.
        shutil.copytree(cls.project / "seed" / "files", cls.files, dirs_exist_ok=True)
        database = cls.class_dir / "database" / "site.sqlite"
        database.parent.mkdir()
        shutil.copyfile(cls.project / "seed" / "site.sqlite", database)
        (cls.docroot / "sites" / "default" / "settings.php").write_text(
            SETTINGS.format(database=json.dumps(str(database))))
        # A project whose lock declares an extension no runtime carries, a version of a carried
        # one no runtime reaches, and no Drush.
        cls.lacking = cls.class_dir / "lacking"
        (cls.lacking / "web" / "core" / "lib").mkdir(parents=True)
        (cls.lacking / "web" / "index.php").write_text("<?php")
        (cls.lacking / "web" / "core" / "lib" / "Drupal.php").write_text("<?php")
        (cls.lacking / "vendor").mkdir()
        (cls.lacking / "vendor" / "autoload.php").write_text("<?php")
        (cls.lacking / "composer.lock").write_text(json.dumps(
            {"packages": [{"name": "acme/absent", "require": {"ext-drupack-absent": "*"}},
                          {"name": "acme/future", "require": {"ext-json": ">=99"}}]}))

    def engine_run(self, *arguments, cwd=None, env=None, wait="drush"):
        return harness.run([str(self.engine), *arguments], cwd=cwd or self.class_dir, env=env,
                           capture_output=True, text=True, timeout=harness.WAITS[wait].seconds)

    def start(self, name, *arguments, cwd=None, env=None, port=None, umask=-1, attach_pty=False, creationflags=0):
        """Starts the engine executable on a port of its own, whose successor is free for the static site,
        waits for /user/login and the ready line, and returns the port and log. Drupal can answer before
        the server writes its stop record, which precedes the ready line. umask is the child's, -1 this
        process's. attach_pty runs the start on a pseudo-terminal, as a person's terminal would."""
        port = port or harness.pick_port()
        log = self.class_dir / f"{name}.log"
        args = [str(self.engine), *arguments, "--foreground", "--listen", f"127.0.0.1:{port}"]
        if attach_pty:
            process, drain = harness.popen_under_pty(args, log, cwd or self.class_dir, env)
            # Cleanups run last first: the stop below ends the process, then the copy finishes.
            self.addCleanup(drain.join, harness.WAITS["stop"].seconds)
        else:
            with open(log, "wb") as handle:
                process = harness.popen(args, cwd=cwd or self.class_dir, env=env, stdout=handle,
                                        stderr=subprocess.STDOUT, start_new_session=True, umask=umask,
                                        creationflags=creationflags)
        self.process = process
        self.addCleanup(harness.stop_process, process, harness.WAITS["stop"].seconds, f": inspect {log}")
        deadline = time.monotonic() + harness.WAITS["start"].seconds
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self.fail(f"the start exited before answering: inspect {log}")
            if self.status(port, "/user/login") == 200:
                harness.wait_for_line(log, 0, "drupack is ready", max(deadline - time.monotonic(), 0))
                return port, log
            time.sleep(0.25)
        self.fail(f"the start did not answer /user/login: inspect {log}")

    @staticmethod
    def status(port, path):
        try:
            with urlopen(f"http://127.0.0.1:{port}{path}", timeout=harness.WAITS["http_request"].seconds) as response:
                return response.status
        except HTTPError as error:
            return error.code
        except (URLError, ConnectionError, TimeoutError):
            return None

    @staticmethod
    def fetch(port, path, headers=None):
        """The status, headers and body of one request, whatever the status, a redirect
        unfollowed. The body is latin-1 text, so encode("latin-1") returns the original bytes."""
        request = Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
        try:
            with harness.REDIRECTS_KEPT.open(request, timeout=harness.WAITS["http_request"].seconds) as response:
                return response.status, response.headers, response.read().decode("latin-1")
        except HTTPError as error:
            return error.code, error.headers, error.read().decode("latin-1")

    def detached_start(self, *arguments, cwd=None, env=None):
        """Starts the engine executable in the background on a port of its own, which the
        case's cleanup stops, and returns the port and the finished start."""
        port = harness.pick_port()
        target = str(cwd or self.class_dir)
        self.addCleanup(self.engine_run, "stop", str(self.project), cwd=target, env=env)
        start = harness.run([str(self.engine), *arguments, "--listen", f"127.0.0.1:{port}"], cwd=target, env=env,
                            capture_output=True, text=True, timeout=harness.WAITS["start"].seconds)
        return port, start

    def snapshot(self, *excluded):
        """Size and modification time of every project file outside the public files directory and
        the excluded project directories."""
        outside = [self.files, *(self.project / name for name in excluded)]
        return {
            path.relative_to(self.project): (path.lstat().st_size, path.lstat().st_mtime_ns)
            for path in self.project.rglob("*")
            if not any(path.is_relative_to(directory) for directory in outside) and not path.is_dir()
        }

    def test_a_trusted_root_serves_the_folder_over_https(self):
        # SSL_CERT_FILE stands in for the system trust store on Linux alone.
        if harness.current_platform() != harness.LINUX or shutil.which("openssl") is None:
            self.skipTest("needs Linux and openssl")
        case_dir = self.class_dir / "https"
        root = write_root(case_dir / "tls")
        port = harness.pick_port()
        log = case_dir / "start.log"
        with open(log, "wb") as handle:
            process = harness.popen(
                [str(self.engine), str(self.project), "--foreground", "--listen", f"127.0.0.1:{port}"],
                cwd=self.class_dir, env=trusted_environment(root.parent, root), stdout=handle,
                stderr=subprocess.STDOUT, start_new_session=True)
        self.addCleanup(harness.stop_process, process, harness.WAITS["stop"].seconds, f": inspect {log}")
        # The ready line follows the probe, which verifies https://127.0.0.1, an address with no SNI.
        harness.wait_for_line(log, 0, "drupack is ready", harness.WAITS["start"].seconds)
        context = ssl.create_default_context(cafile=str(root))
        with urlopen(f"https://127.0.0.1:{port}/user/login", context=context,
                     timeout=harness.WAITS["http_request"].seconds) as response:
            self.assertEqual(response.status, 200)
        self.assertIn(f"URL:     https://127.0.0.1:{port}\n", log.read_text(errors="replace"))

    def test_version_names_the_runtime_components_and_composer(self):
        lines = version_cases.version_lines(self.engine)[1:]
        self.assertEqual([line.split(" ")[0] for line in lines], [*version_cases.RUNTIME_COMPONENTS, "Composer"])
        for line in lines:
            self.assertRegex(line, rf" {version_cases.RELEASE}$")

    def test_php_reads_the_engine_release_in_a_command_and_in_a_request(self):
        # --version prints "drupack RELEASE (drupack RELEASE, LIBC)", the libc on Linux alone.
        release = version_cases.version_lines(self.engine)[0].split("(drupack ", 1)[1].rstrip(")").split(",")[0]
        code = "echo getenv('DRUPACK_VERSION');"
        command = self.engine_run("php", "-r", code, env=dict(os.environ, DRUPACK_VERSION="inherited"))
        self.assertEqual((command.returncode, command.stdout), (0, release), command.stderr)
        self.marker("engine-case-version.php", f"<?php {code}")
        port, log = self.start("release-variable", str(self.project))
        self.assertEqual(self.fetch(port, "/engine-case-version.php")[2], release, f"inspect {log}")

    def test_php_runs_the_image_tools_from_path_in_a_command_and_in_a_request(self):
        want = {tool: {"dir": "tools", "status": 0, "smaller": True, "same": True} for tool in ("oxipng", "jpegtran")}
        command = self.engine_run("php", "-r", IMAGE_TOOLS_PROBE)
        self.assertEqual((command.returncode, json.loads(command.stdout or "{}")), (0, want), command.stderr)
        self.marker("engine-case-image-tools.php", "<?php " + IMAGE_TOOLS_PROBE)
        port, log = self.start("image-tools", str(self.project))
        self.assertEqual(json.loads(self.fetch(port, "/engine-case-image-tools.php")[2]), want, f"inspect {log}")
        oxipng = (BUILDER / "oxipng.txt").read_text()
        release = next(line.split()[1] for line in oxipng.splitlines() if line.startswith("release "))
        self.assertEqual(self.engine_run("oxipng", "--version").stdout.strip(), f"oxipng {release}")
        libraries = (BUILDER / "library-versions.txt").read_text()
        release = next(line.split()[1] for line in libraries.splitlines() if line.startswith("libjpeg "))
        self.assertIn(f"libjpeg-turbo version {release} ", self.engine_run("jpegtran", "-version").stderr)

    def marker(self, relative, content):
        """Writes a file into the served docroot for the length of the test, with the
        directories it has to create."""
        path = self.docroot / relative
        created = None
        ancestor = path.parent
        while not ancestor.exists():
            created, ancestor = ancestor, ancestor.parent
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
        if created is None:
            self.addCleanup(path.unlink)
        else:
            self.addCleanup(shutil.rmtree, created)

    def test_the_htaccess_sources_are_the_ones_the_guards_reproduce(self):
        # The files guards.caddy reproduces by hand. The scaffold copy is core's own.
        sources = {
            self.docroot / "core/assets/scaffold/files/htaccess":
                "1422931a25b6b7cdccd344b29ff93dcc6e5d99640f5a5eba6160a3f2b3d721b5",
            self.project / "vendor/.htaccess":
                "4f62c1eb3b42589fccb318763f5012794152d667d159a930a90e5081b83fe1ef",
            self.docroot / "core/lib/Drupal/Component/FileSecurity/FileSecurity.php":
                "3459cec95df72c653f90db84f1f964f73bbe34f7edf29622960467c2aaf9a840",
        }
        for path, expected in sources.items():
            relative = path.relative_to(self.project)
            with self.subTest(source=str(relative)):
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected,
                                 f"{relative} changed: re-read launcher/internal/caddyfile/fragments/guards.caddy and refusals.caddy against it, then move this hash")

    def test_the_guards_reproduce_the_htaccess_rules(self):
        # A body holding a marker means the file was served or the script ran.
        for relative in ("modules/probe/probe.php", "modules/probe/upper.PHP", "core/probe-core.php",
                         "probe-root.php", "sites/default/files/probe.php"):
            self.marker(relative, PHP_MARKER)
        for relative in ("vendor/notes.txt", "sites/default/files/config_probe/sync/plain.txt",
                         "package-lock.json", ".well-known/probe.txt", ".well-known/.hidden",
                         ".well-known-evil/x.txt", "probe.sqlite", "sites/default/files/.probe",
                         ".drupack/route.caddy"):
            self.marker(relative, TEXT_MARKER)
        self.marker("probe.svgz", gzip.compress(SVG_MARKER))
        self.marker("probe-proxy.php", '<?php echo "proxy=", var_export($_SERVER["HTTP_PROXY"] ?? null, true);')
        self.marker("css/css_probe.css", TEXT_MARKER)
        self.marker("css/css_probe.css.gz", gzip.compress(TEXT_MARKER.encode()))
        self.marker("probe-dir/index.html", TEXT_MARKER)
        self.marker("probe-both/index.html", TEXT_MARKER)
        self.marker("probe-both/index.php", PHP_MARKER)
        # Core's installer stands in for a marker, since the exemption names its path.
        installer = self.docroot / "core" / "install.php"
        original = installer.read_bytes()
        self.addCleanup(installer.write_bytes, original)
        installer.write_text('<?php echo "rewrite=", $_GET["rewrite"] ?? "unset", " x=", $_GET["x"] ?? "unset";')
        port, _ = self.start("htaccess-rules", str(self.project))
        refused = {
            "php below the root": (403, ["/modules/probe/probe.php", "/modules/probe/probe.php/x",
                                         "/modules/probe/PROBE.PHP", "/modules/probe/probe%2ephp",
                                         "/modules/probe/probe.php.", "/modules/probe/probe.php%20/x",
                                         "/core/lib/Drupal.php", "/autoload.php", "/core/probe-core.php/x"]),
            "site configuration": (403, ["/sites/default/settings.php", "/sites/default/settings.php/x",
                                         "/sites/default/SETTINGS.PHP", "/sites/default/default.services.yml",
                                         "/sites/default/settings.txt"]),
            "dotted segment": (403, ["/.well-known/.hidden", "/.well-known-evil/x.txt",
                                     "/sites/default/files/.probe", "/.drupack/route.caddy"]),
            "protected name": (403, ["/package-lock.json", "/PACKAGE-LOCK.JSON", "/probe.sqlite",
                                     "/core/composer.json", "/clients/acme.inc", "/Tag"]),
            "protected directory": (403, ["/vendor/notes.txt", "/vendor/",
                                          "/sites/default/files/config_probe/sync/plain.txt"]),
            "public storage php": (404, ["/sites/default/files/probe.php", "/sites/default/files/probe.php/x",
                                         "/sites/default/files/PROBE.PHP"]),
            # A browser drops the tab from the third shape.
            "host-like path": (403, ["//evil.example/../probe-dir", "/%5Cevil.example/../probe-dir",
                                     "/%09/evil.example/../../probe-dir", "//probe-both"]),
            # Windows opens these as the files the slash forms name.
            "backslash": (403, ["/modules%5Cx%5Cy.php", "/sites%5Cdefault%5Cfiles%5Cprobe.php",
                                "/sites%5Cdefault%5Csettings.php", "/SITES%5CDEFAULT%5CSETTINGS.PHP."]),
        }
        for rule, (expected, paths) in refused.items():
            for path in paths:
                with self.subTest(rule=rule, path=path):
                    status, _, body = self.fetch(port, path)
                    self.assertEqual(status, expected, body[:200])
                    self.assertNotIn(PHP_MARKER_OUTPUT, body)
                    self.assertNotIn(TEXT_MARKER, body)
        for path, expected in (("/.well-known/probe.txt", TEXT_MARKER), ("/core/probe-core.php", PHP_MARKER_OUTPUT),
                               ("/probe-root.php", PHP_MARKER_OUTPUT)):
            with self.subTest(rule="allowed", path=path):
                status, _, body = self.fetch(port, path)
                self.assertEqual(status, 200, body[:200])
                self.assertIn(expected, body)
        # A refused name matches by name and case alone.
        for path in ("/tag", "/template", "/entries/2024", "/vendor/acme", "/private", "/clients/acme.inc/edit",
                     "/core/rebuild.php"):
            with self.subTest(rule="reaches drupal", path=path):
                self.assertNotEqual(self.fetch(port, path)[0], 403)
        with self.subTest(rule="missing favicon"):
            self.assertEqual(self.fetch(port, "/favicon.ico")[::2], (404, ""))
        # Once per response, a page's own header replaced.
        for path in ("/user/login", "/core/misc/drupal.js", "/autoload.php"):
            with self.subTest(rule="nosniff", path=path):
                _, headers, _ = self.fetch(port, path)
                self.assertEqual(headers.get_all("X-Content-Type-Options"), ["nosniff"])
        with self.subTest(rule="svgz"):
            status, headers, body = self.fetch(port, "/probe.svgz")
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Content-Type"), "image/svg+xml")
            self.assertEqual(headers.get("Content-Encoding"), "gzip")
            self.assertEqual(gzip.decompress(body.encode("latin-1")), SVG_MARKER)
            status, headers, _ = self.fetch(port, "/missing.svgz")
            self.assertEqual((status, headers.get("Content-Encoding")), (404, None))
        with self.subTest(rule="proxy header"):
            _, _, body = self.fetch(port, "/probe-proxy.php", {"Proxy": "http://evil.example"})
            self.assertEqual(body, "proxy=NULL")
        for path, location in (("/install.php?a=1", "/core/install.php?a=1"), ("/rebuild.php", "/core/rebuild.php")):
            with self.subTest(rule="installer redirect", path=path):
                status, headers, _ = self.fetch(port, path)
                self.assertEqual((status, headers.get("Location")), (301, location))
        with self.subTest(rule="installer below the root refused, not redirected"):
            self.assertEqual(self.fetch(port, "/modules/core/install.php")[0], 403)
        with self.subTest(rule="rewrite=ok"):
            self.assertEqual(self.fetch(port, "/core/install.php?x=1")[2], "rewrite=ok x=1")
        with self.subTest(rule="precompressed aggregate"):
            status, headers, body = self.fetch(port, "/css/css_probe.css", {"Accept-Encoding": "gzip"})
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Content-Encoding"), "gzip")
            self.assertIn("Accept-Encoding", headers.get("Vary", ""))
            self.assertEqual(gzip.decompress(body.encode("latin-1")).decode(), TEXT_MARKER)
            status, headers, body = self.fetch(port, "/css/css_probe.css")
            self.assertEqual((status, headers.get("Content-Encoding"), body), (200, None, TEXT_MARKER))
        with self.subTest(rule="html index"):
            status, headers, _ = self.fetch(port, "/probe-dir?q=1")
            self.assertEqual((status, headers.get("Location")), (301, "/probe-dir/?q=1"))
            self.assertEqual(self.fetch(port, "/probe-dir/")[2], TEXT_MARKER)
            self.assertEqual(self.fetch(port, "/probe-both/")[0], 403)
        # A missing file or a directory carries Drupal's header alone.
        for path, expected in (("/core/misc/drupal.js", "max-age=31536000,public,immutable"),
                               ("/robots.txt", "max-age=31536000"), ("/probe-dir/", "max-age=31536000"),
                               ("/css/css_probe.css", "max-age=31536000")):
            with self.subTest(rule="cache", path=path):
                self.assertEqual(self.fetch(port, path)[1].get_all("Cache-Control"), [expected])
        for path in ("/sites/default/files/absent.png", "/modules/probe/", "/user/login"):
            with self.subTest(rule="cache", path=path):
                values = self.fetch(port, path)[1].get_all("Cache-Control")
                self.assertEqual(len(values), 1, values)
                self.assertIn("no-cache", values[0])

    def test_a_project_snippet_runs_after_the_guards(self):
        # The project's route file is imported after the guards, so its respond on a guarded
        # path never answers.
        self.marker("modules/probe/probe.php", PHP_MARKER)
        self.marker("css/css_probe.css", TEXT_MARKER)
        self.start_file("route.caddy", 'header X-Project-Rule applied\n'
                                       'redir /old-path /new-path 301\n'
                                       'respond /modules/probe/probe.php "unlocked" 200\n')
        port, _ = self.start("project-snippet", str(self.project))
        for path in ("/user/login", "/core/misc/drupal.js", "/css/css_probe.css"):
            with self.subTest(path=path):
                self.assertEqual(self.fetch(port, path)[1].get("X-Project-Rule"), "applied")
        status, headers, _ = self.fetch(port, "/old-path")
        self.assertEqual((status, headers.get("Location")), (301, "/new-path"))
        status, _, body = self.fetch(port, "/modules/probe/probe.php")
        self.assertEqual(status, 403)
        self.assertNotIn("unlocked", body)

    def test_a_start_serves_the_folder_and_writes_only_its_files(self):
        before = self.snapshot()
        port, log = self.start("start-directory", str(self.project))
        self.assertEqual(self.status(port, "/"), 200)
        self.assertEqual(self.status(port, "/sites/default/settings.php"), 403)
        command = harness.wait_for_line(log, 0, "  Login:   run ", harness.WAITS["start"].seconds)
        self.assertNotIn(harness.LINK_PATH, log.read_text())
        self.assertEqual(command, f"{self.engine} drush user:login --uri=http://127.0.0.1:{port}")
        minted = self.engine_run("drush", "user:login", "--no-browser", f"--uri=http://127.0.0.1:{port}", cwd=self.project)
        self.assertEqual(minted.returncode, 0, minted.stderr)
        link = urlsplit(minted.stdout.strip())
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=harness.WAITS["http_request"].seconds)
        connection.request("GET", link.path)
        response = connection.getresponse()
        self.assertEqual(response.status, 302, f"the login link did not sign in: inspect {log}")
        self.assertIn("SESS", response.getheader("Set-Cookie", ""))
        connection.close()
        refused = self.engine_run("restart", str(self.project))
        self.assertEqual(refused.returncode, 1, f"{refused.stdout}{refused.stderr}")
        self.assertIn("in the foreground", refused.stderr)
        self.assertEqual(self.status(port, "/user/login"), 200, "the refused restart stopped the server")
        stop = self.engine_run("stop", str(self.project))
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertIsNone(self.status(port, "/"), "the server still answers after stop")
        self.doCleanups()
        self.assertEqual(self.snapshot(), before, "the start changed the project outside its public files directory")

    def test_a_detached_start_in_the_folder_runs_until_stop_ends_it_and_leaves_the_project_unchanged(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        # Drupal's handler keeps an uncaught error out of PHP's log, so PHP's takes this one.
        settings.write_text(original + """
if (isset($_GET['drupack-log-case'])) {
  restore_exception_handler();
  drupack_fatal_case();
}
""")
        before = self.snapshot()
        not_running = self.engine_run("status", str(self.project))
        self.assertEqual(not_running.returncode, 3, f"{not_running.stdout}{not_running.stderr}")
        self.assertIn("is not running", not_running.stdout)
        port, start = self.detached_start(cwd=self.project)
        self.assertEqual(start.returncode, 0, f"the start exited non-zero: {start.stdout}{start.stderr}")
        self.assertIn("  Login:   run ", start.stdout)
        self.assertNotIn(harness.LINK_PATH, start.stdout)
        self.assertIn("runs in the background. Stop it with:", start.stdout)
        self.assertNotIn("redirected default logger", start.stdout)
        self.assertNotIn("Press Ctrl+C", start.stdout)
        self.assertEqual(self.status(port, "/"), 200)
        status = self.engine_run("status", str(self.project))
        self.assertEqual(status.returncode, 0, f"{status.stdout}{status.stderr}")
        self.assertIn("in the background.", status.stdout)
        self.assertIn("  URL:    http://", status.stdout)
        self.assertIn(f":{port}\n", status.stdout)
        logs_line = start.stdout.split("  Logs:    ")[1].splitlines()[0]
        self.assertIn(f"  Logs:   {logs_line}\n", status.stdout)
        self.assertIn(f"  Words:  {self.engine} --listen 127.0.0.1:{port}\n", status.stdout)
        self.assertIn("\nDrush status:\n", status.stdout)
        self.assertRegex(status.stdout, r"\n  +Drupal version +: \d+\.")
        # Caddy's log goes to a file that rolls, and the start's own output to server.log.
        logs = Path(logs_line).expanduser()
        output, caddy = logs / "server.log", logs / "caddy.log"
        self.assertTrue(output.is_file() and caddy.is_file(), f"no server.log and caddy.log in {logs}")
        self.assertEqual(self.status(port, "/?drupack-log-case"), 500)
        harness.wait_for_text(caddy, "drupack_fatal_case")
        self.assertNotIn("drupack_fatal_case", output.read_text(errors="replace"))
        stop = self.engine_run("stop", cwd=self.project)
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertIn("stopped", stop.stdout)
        self.assertIsNone(self.status(port, "/"), "the server still answers after stop")
        again = self.engine_run("stop", str(self.project))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("is not running", again.stdout)
        after = self.engine_run("status", str(self.project))
        self.assertEqual(after.returncode, 3, f"{after.stdout}{after.stderr}")
        self.assertEqual(self.snapshot(), before, "the start or stop changed the project outside its public files directory")

    def test_restart_replays_a_detached_start_from_another_directory(self):
        first, second = self.class_dir / "restart-first", self.class_dir / "restart-second"
        for directory in (first, second):
            directory.mkdir(exist_ok=True)
            (directory / "a.log").unlink(missing_ok=True)
        port, start = self.detached_start(str(self.project), "--access-log=a.log", cwd=first)
        self.assertEqual(start.returncode, 0, f"{start.stdout}{start.stderr}")
        self.assertIn(f"Stop it with:\n\n    {self.engine} stop {self.project}\n", start.stdout)
        self.assertEqual(self.status(port, "/user/login"), 200)
        restart = self.engine_run("restart", str(self.project), cwd=second, wait="start")
        self.assertEqual(restart.returncode, 0, f"{restart.stdout}{restart.stderr}")
        self.assertIn("stopped.", restart.stdout)
        self.assertEqual(self.status(port, "/user/login?after-restart"), 200)
        # Caddy writes the line after the response headers reach the client.
        harness.wait_for_text(first / "a.log", "after-restart")
        self.assertFalse((second / "a.log").exists(), "the restart resolved --access-log from its own directory")
        command = f"    {self.engine} stop {self.project}\n"
        self.assertIn(f"Stop it with:\n\n{command}", restart.stdout)
        stop = harness.run(shlex.split(command, posix=os.name != "nt"), cwd=second,
                           capture_output=True, text=True, timeout=harness.WAITS["stop"].seconds + 30)
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertIsNone(self.status(port, "/"), "the printed command left the server running")

    def test_a_watched_second_start_on_a_served_folder_hands_over(self):
        if harness.current_platform() == harness.WINDOWS:
            self.skipTest("the browser recorder is a shell script")
        _, log = self.start("handover-first", str(self.project))
        url = harness.wait_for_line(log, 0, "  URL:     ", harness.WAITS["start"].seconds)
        script, recorded = harness.install_recorder(self.class_dir / "handover-recorder")
        env = dict(os.environ, PATH=f"{script.parent}{os.pathsep}{os.environ.get('PATH', '')}")
        # --console-owned stands for a person watching, without a terminal.
        second = harness.run([str(self.engine), "--console-owned", str(self.project), "--listen", f"127.0.0.1:{harness.pick_port()}"],
                             cwd=self.class_dir, env=env, capture_output=True, text=True,
                             timeout=harness.WAITS["start"].seconds)
        self.assertEqual(second.returncode, 0, f"{second.stdout}{second.stderr}")
        self.assertIn(f"  URL:     {url}\n", second.stdout)
        link = next(line.split(None, 1)[1] for line in second.stdout.splitlines() if line.startswith("  Login:"))
        self.assertIn("/user/reset/1/", link)
        opened = harness.wait_for_recorded_url(recorded, harness.WAITS["browser_open"].seconds)
        self.assertEqual(recorded.read_text().splitlines(), [link], "the hand-over opened another page than the link")
        self.assertEqual(opened, link)

    def test_a_start_inside_the_drain_after_ctrl_break_says_it_already_serves(self):
        if harness.current_platform() != harness.WINDOWS:
            self.skipTest("the launcher outlives Ctrl+Break only on Windows")
        # A new process group takes Ctrl+Break and ignores Ctrl+C, as a console's foreground start does.
        port, _ = self.start("drain", str(self.project), creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        entered = self.class_dir / "drain-entered"
        entered.unlink(missing_ok=True)
        # Caddy finishes an in-flight PHP request before it stops, so the request holds the lease past the refusal.
        self.marker("drain.php", f"<?php touch({entered.as_posix()!r}); sleep({harness.WAITS['drain_request'].seconds});")
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            slow = pool.submit(self.status, port, "/drain.php")
            deadline = time.monotonic() + harness.WAITS["http_request"].seconds
            while not entered.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(entered.exists(), "the slow request never reached PHP")
            os.kill(self.process.pid, signal.CTRL_BREAK_EVENT)
            second = self.engine_run(str(self.project), "--listen", f"127.0.0.1:{harness.pick_port()}")
            self.assertEqual(second.returncode, 1, second.stdout)
            self.assertIn(f"drupack already serves {self.project.as_posix()}", second.stderr)
            self.assertEqual(slow.result(), 200, "the drain cut the request short")
        self.process.wait(timeout=harness.WAITS["stop"].seconds)

    def test_clean_keeps_a_served_folders_entry_and_removes_it_once_stopped(self):
        # A cache of its own: the run's shared cache holds the site executable's entries too.
        cache = harness.reserved_dir(self.class_dir / "clean-cache")
        env = {**os.environ, "DRUPACK_CACHE_DIR": str(cache)}
        _, start = self.detached_start(str(self.project), env=env)
        self.assertEqual(start.returncode, 0, f"{start.stdout}{start.stderr}")
        served = self.engine_run("clean", env=env)
        self.assertEqual(served.returncode, 0, served.stderr)
        self.assertEqual(len([path for path in (cache / "folders").iterdir() if path.is_dir()]), 1,
                         f"clean removed the served folder's entry: {served.stdout}")

        stop = self.engine_run("stop", str(self.project), env=env)
        self.assertEqual(stop.returncode, 0, stop.stderr)
        cleaned = self.engine_run("clean", env=env)
        self.assertEqual(cleaned.returncode, 0, cleaned.stderr)
        self.assertEqual([path for path in (cache / "folders").iterdir() if path.is_dir()], [],
                         f"clean left a folder entry: {cleaned.stdout}")

    def test_a_start_serves_a_folder_whose_path_holds_a_space(self):
        spaced = self.class_dir / "spaced project"
        shutil.copytree(self.project, spaced, symlinks=True)
        temporary = harness.fresh_dir(self.class_dir / "start-space-temporary")
        env = dict(os.environ, TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
        port, _ = self.start("start-space", str(spaced), env=env)
        self.assertEqual(self.status(port, "/"), 200)
        self.assertEqual(list(temporary.glob("*Caddyfile*")), [], "the start wrote a Caddyfile into the temporary directory")

    def test_a_folder_is_served_on_its_drupack_site_name(self):
        named = self.class_dir / "My Shop"
        shutil.copytree(self.project, named, symlinks=True)
        self.with_subdomain(None, named)
        port, log = self.start("start-named", str(named), env=dict(os.environ, DRUPACK_DNS_ANSWER="127.0.0.1"))
        self.assertIn(f"URL:     http://my-shop.drupack.site:{port}\n", log.read_text(errors="replace"))
        request = Request(f"http://127.0.0.1:{port}/user/login", headers={"Host": f"my-shop.drupack.site:{port}"})
        with urlopen(request, timeout=harness.WAITS["http_request"].seconds) as response:
            self.assertEqual(response.status, 200)

    def test_a_loopback_start_answers_no_name_of_another_site(self):
        # A page that points its own name at 127.0.0.1 sends that name as its Host.
        port, _ = self.start("start-foreign-host", str(self.project))
        self.assert_refuses_the_name(port, f"evil.example:{port}")
        self.assertEqual(self.status(port, "/user/login"), 200)

    def assert_refuses_the_name(self, port, host):
        status, _, body = self.fetch(port, "/user/login", {"Host": host})
        self.assertEqual(status, 421)
        self.assertTrue(body.startswith("This server does not answer this host name; start it with --host NAME"), body)

    def test_a_loopback_start_answers_the_host_it_names(self):
        # A proxy on the same machine forwards the public name with no port.
        port, log = self.start("start-host", str(self.project), "--host", "www.example.org")
        self.assertIn(f"URL:     http://www.example.org:{port}\n", log.read_text(errors="replace"))
        status, _, body = self.fetch(port, "/user/login", {"Host": "www.example.org"})
        self.assertEqual(status, 200)
        self.assertIn("<form", body)
        self.assert_refuses_the_name(port, f"evil.example:{port}")

    def with_subdomain(self, value, project=None):
        """Sets extra.drupack.subdomain in a project's composer.json until the case ends, or removes it
        for None. The project defaults to the site's copy, whose composer.json sets one."""
        composer = (project or self.project) / "composer.json"
        original = composer.read_text()
        self.addCleanup(composer.write_text, original)
        content = json.loads(original)
        drupack = content.setdefault("extra", {}).setdefault("drupack", {})
        if value is None:
            drupack.pop("subdomain", None)
        else:
            drupack["subdomain"] = value
        composer.write_text(json.dumps(content, indent=4))

    def test_a_folder_with_a_subdomain_is_served_on_it(self):
        self.with_subdomain("shop")
        port, log = self.start("start-subdomain", str(self.project), env=dict(os.environ, DRUPACK_DNS_ANSWER="127.0.0.1"))
        self.assertIn(f"URL:     http://shop.drupack.site:{port}\n", log.read_text(errors="replace"))
        request = Request(f"http://127.0.0.1:{port}/user/login", headers={"Host": f"shop.drupack.site:{port}"})
        with urlopen(request, timeout=harness.WAITS["http_request"].seconds) as response:
            self.assertEqual(response.status, 200)

    def test_a_stop_ends_a_request_that_is_still_running(self):
        # FrankenPHP waits 30s for a running request before it forces the stop, the
        # harness's own stop wait, so only the runtime's 10s deadline passes this case.
        sleeper = self.class_dir / "sleeper"
        (sleeper / "web" / "core" / "lib").mkdir(parents=True)
        (sleeper / "web" / "core" / "lib" / "Drupal.php").write_text("<?php")
        (sleeper / "web" / "index.php").write_text(
            "<?php if ($_SERVER['REQUEST_URI'] !== '/user/login') { sleep(60); } echo 'ok';")
        port, _ = self.start("start-sleeper", str(sleeper))
        request = threading.Thread(target=self.status, args=(port, "/"), daemon=True)
        request.start()
        time.sleep(1)
        self.doCleanups()

    def test_a_start_without_drush_serves_with_no_login_link(self):
        bare = self.class_dir / "bare"
        (bare / "web" / "core" / "lib").mkdir(parents=True)
        (bare / "web" / "core" / "lib" / "Drupal.php").write_text("<?php")
        (bare / "web" / "index.php").write_text("<?php echo 'ok';")
        _, log = self.start("start-bare", str(bare))
        output = log.read_text()
        self.assertIn(f"No login link: {bare.as_posix()} has no Drush.", output)
        self.assertNotIn("  Login:", output)

    def test_a_start_refuses_a_lock_the_runtime_extensions_do_not_meet(self):
        result = self.engine_run(str(self.lacking))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("drupack-absent: acme/absent", result.stderr)
        self.assertIn("does not satisfy >=99: acme/future", result.stderr)

    def test_a_folder_without_composer_json_serves_its_web_directory(self):
        if harness.SITE["docroot"] != "web":
            self.skipTest("the site under test keeps its docroot outside web")
        composer = self.project / "composer.json"
        aside = self.class_dir / "composer.json.aside"
        composer.rename(aside)
        self.addCleanup(aside.rename, composer)
        port, log = self.start("start-no-composer", str(self.project))
        self.assertEqual(self.status(port, "/user/login"), 200, f"inspect {log}")

    def test_drush_runs_the_drush_of_the_project_holding_the_working_directory(self):
        result = self.engine_run("drush", "status", "--field=db-driver", cwd=self.docroot / "core")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "sqlite")
        version = self.engine_run("drush", "status", "--field=drupal-version", cwd=self.docroot / "core")
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertRegex(version.stdout.strip(), r"^\d+\.\d+\.\d+")

    def test_drush_child_processes_run_on_the_runtime_php_with_no_php_on_path(self):
        version = self.engine_run("php", "-r", "echo PHP_VERSION;")
        self.assertEqual(version.returncode, 0, version.stderr)
        empty = harness.fresh_dir(self.class_dir / "empty-path")
        child = "passthru('php -r \"echo PHP_VERSION;\"');"
        result = self.engine_run("drush", "php:eval", child, cwd=self.project,
                                 env=dict(os.environ, PATH=str(empty)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), version.stdout)

    def test_a_file_the_engine_server_writes_keeps_the_callers_umask(self):
        if harness.current_platform() == harness.WINDOWS:
            self.skipTest("Windows files have no mode bits")
        written = harness.fresh_dir(self.class_dir / "shared-umask") / "written.txt"
        script = self.docroot / "engine-case-umask.php"
        script.write_text(f"<?php file_put_contents({json.dumps(str(written))}, 'x'); echo 'written';")
        self.addCleanup(script.unlink)
        port, log = self.start("shared-umask", str(self.project), umask=0o002)
        self.assertEqual(self.fetch(port, "/engine-case-umask.php")[2], "written", f"inspect {log}")
        # file_put_contents creates 0666 less the umask, so 0664 shows the server ran under 002.
        self.assertEqual(stat.S_IMODE(written.stat().st_mode), 0o664, oct(written.stat().st_mode))

    def test_a_request_child_process_runs_on_the_runtime_php_with_no_php_on_path(self):
        version = self.engine_run("php", "-r", "echo PHP_VERSION;")
        self.assertEqual(version.returncode, 0, version.stderr)
        script = self.docroot / "engine-case-child.php"
        script.write_text("<?php passthru('php -r \"echo PHP_VERSION;\"');")
        self.addCleanup(script.unlink)
        empty = harness.fresh_dir(self.class_dir / "empty-server-path")
        port, log = self.start("request-child", str(self.project), env=dict(os.environ, PATH=str(empty)))
        with urlopen(f"http://127.0.0.1:{port}/engine-case-child.php",
                     timeout=harness.WAITS["http_request"].seconds) as response:
            self.assertEqual(response.read().decode(), version.stdout, f"inspect {log}")

    def uninstall(self):
        """Points the project's settings at a database no installer has run, until the case ends."""
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        database = harness.fresh_dir(self.class_dir / f"uninstalled-{self._testMethodName}") / "site.sqlite"
        settings.write_text(SETTINGS.format(database=json.dumps(str(database))))

    def test_a_start_on_a_project_with_no_settings_file_prints_the_installer_address(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        settings.unlink()
        port, log = self.start("no-settings", str(self.project))
        output = log.read_text()
        self.assertIn(f"  Install: http://127.0.0.1:{port}/core/install.php\n", output)
        self.assertNotIn("  Login:", output)
        self.assertNotIn("No login link", output)

    def watched_start(self, name):
        """Starts the project under a pseudo-terminal with a recorder posing as the browser
        opener, and returns the port, the log and the one URL the recorder received."""
        script, recorded = harness.install_recorder(self.class_dir / f"{name}-recorder")
        env = dict(os.environ, PATH=f"{script.parent}{os.pathsep}{os.environ.get('PATH', '')}")
        port, log = self.start(name, str(self.project), env=env, attach_pty=True)
        opened = harness.wait_for_recorded_url(recorded, harness.WAITS["browser_open"].seconds)
        self.assertEqual(recorded.read_text().splitlines(), [opened], "the start opened more than one page")
        return port, log, opened

    def test_an_uninstalled_project_prints_the_installer_address_and_a_watched_start_opens_it(self):
        self.uninstall()
        if harness.current_platform() == harness.WINDOWS:
            # The browser recorder is a shell script, so no page is recorded.
            port, log = self.start("uninstalled", str(self.project))
            opened = None
        else:
            port, log, opened = self.watched_start("watched-uninstalled")
        installer = f"http://127.0.0.1:{port}/core/install.php"
        self.assertEqual(harness.wait_for_line(log, 0, "  Install: ", harness.WAITS["start"].seconds), installer)
        output = log.read_text()
        self.assertNotIn("  Login:", output)
        self.assertNotIn("No login link", output)
        if opened is not None:
            self.assertEqual(opened, installer, f"inspect {log}")

    def test_a_watched_start_opens_the_printed_login_link(self):
        if harness.current_platform() == harness.WINDOWS:
            self.skipTest("the browser recorder is a shell script")
        _, log, opened = self.watched_start("watched-installed")
        link = harness.wait_for_line(log, 0, "  Login:   ", harness.WAITS["start"].seconds)
        self.assertIn("/user/reset/1/", link)
        self.assertEqual(opened, link, f"inspect {log}")

    def test_dr_runs_drupal_cores_command_line(self):
        result = self.engine_run("dr", "list", cwd=self.project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("cache:rebuild", result.stdout)

    def edit_json(self, path, edit):
        """Rewrites the project's JSON file through edit, until the case ends."""
        original = path.read_text()
        self.addCleanup(path.write_text, original)
        content = json.loads(original)
        edit(content)
        path.write_text(json.dumps(content, indent=4))

    def with_mercure(self):
        """Sets extra.drupack.mercure in the project's composer.json and adds the probe that
        publishes through mercure_publish(), until the case ends."""
        self.edit_json(self.project / "composer.json",
                       lambda content: content.setdefault("extra", {}).setdefault("drupack", {}).update(mercure=True))
        probe = self.docroot / "mercure-probe.php"
        probe.write_text("<?php echo mercure_publish('drupack/probe', (string) ($_GET['data'] ?? ''), true);")
        self.addCleanup(probe.unlink)

    def hub_entry(self, port):
        """The folder's cache entry holding the hub a start on port recorded."""
        root = os.environ["DRUPACK_CACHE_DIR"]
        listen = f"127.0.0.1:{port}"
        entries = [path.parent for path in Path(root, "folders").glob("*/listener")
                   if json.loads(path.read_text())["listen"] == listen]
        self.assertEqual(len(entries), 1, f"entries recording {listen}: {entries}")
        return entries[0]

    def test_a_project_with_the_mercure_key_serves_the_hub_from_its_cache_entry_and_drush_sees_it(self):
        self.with_mercure()
        before = self.snapshot()
        port, log = self.start("mercure", str(self.project))
        entry = self.hub_entry(port)
        secrets = {name: (entry / f"mercure_{name}_secret").read_text() for name in ("publisher", "subscriber")}
        stream = Stream(port, token(secrets["subscriber"], port, "subscribe"))
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=harness.WAITS["http_request"].seconds)
        try:
            self.assertEqual(stream.response.status, 200, f"inspect {log}")
            stream.read_until(":")
            with urlopen(f"http://127.0.0.1:{port}/mercure-probe.php?data=live",
                         timeout=harness.WAITS["http_request"].seconds) as response:
                update = response.read().decode()
            stream.read_until(f"id: {update}\ndata: live\n")
            connection.request("POST", HUB, body=f"topic={TOPIC}&data=posted&private=on", headers={
                "Authorization": f"Bearer {token(secrets['publisher'], port, 'publish')}",
                "Content-Type": "application/x-www-form-urlencoded"})
            response = connection.getresponse()
            posted = response.read().decode()
            self.assertEqual(response.status, 200, posted)
            stream.read_until(f"id: {posted}\ndata: posted\n")
        finally:
            connection.close()
            stream.close()
        for name, secret in secrets.items():
            self.assertRegex(secret, r"^[0-9a-f]{64}$", name)
            if harness.current_platform() != harness.WINDOWS:
                self.assertEqual(stat.S_IMODE((entry / f"mercure_{name}_secret").stat().st_mode), 0o600, name)
        self.assertTrue((entry / "mercure.db").is_file())
        self.assertEqual(self.snapshot(), before, "the hub wrote into the project folder")
        code = "echo json_encode(array_map('getenv', ['DRUPACK_MERCURE_URL', 'DRUPACK_MERCURE_PUBLISHER_SECRET', 'DRUPACK_MERCURE_SUBSCRIBER_SECRET']));"
        result = self.engine_run("drush", "php:eval", code, cwd=self.project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            f"http://127.0.0.1:{port}{HUB}",
            secrets["publisher"],
            secrets["subscriber"],
        ])

    def test_a_project_without_the_mercure_key_serves_no_hub(self):
        port, log = self.start("no-mercure", str(self.project))
        self.assertEqual(self.status(port, f"{HUB}?match={TOPIC}"), 404, f"inspect {log}")

    def start_file(self, name, text):
        """Writes name into the project's .drupack folder until the case ends, and returns it."""
        file = self.project / ".drupack" / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(text)
        self.addCleanup(shutil.rmtree, file.parent, ignore_errors=True)
        return file

    def with_hub_file(self, text):
        """Writes the project's hub file until the case ends, and returns it."""
        return self.start_file("mercure.caddy", text)

    def test_a_hub_file_lets_a_subscriber_without_a_token_in(self):
        self.with_mercure()
        self.with_hub_file("anonymous\n")
        port, log = self.start("hub-anonymous", str(self.project))
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=harness.WAITS["http_request"].seconds)
        try:
            connection.request("GET", f"{HUB}?match={TOPIC}", headers={"Accept": "text/event-stream"})
            self.assertEqual(connection.getresponse().status, 200, f"inspect {log}")
        finally:
            connection.close()

    def test_drupack_keeps_its_hub_settings_over_a_hub_file(self):
        # A cookie of Drupack's name, a token whose aud is Drupack's address, and a replay,
        # which the local transport has no history for, each show Drupack's line won.
        self.with_mercure()
        self.with_hub_file('cookie_name other\n'
                           'resource_identifier "https://elsewhere.example/.well-known/mercure"\n'
                           'transport local\n')
        port, log = self.start("hub-pinned", str(self.project))
        secret = (self.hub_entry(port) / "mercure_subscriber_secret").read_text()

        def publish(data):
            with urlopen(f"http://127.0.0.1:{port}/mercure-probe.php?data={data}",
                         timeout=harness.WAITS["http_request"].seconds) as response:
                return response.read().decode()

        first = publish("first")
        publish("second")
        stream = Stream(port, token(secret, port, "subscribe"), last_event_id=first, cookie=True)
        try:
            self.assertEqual(stream.response.status, 200, f"inspect {log}")
            stream.read_until("data: second\n")
        finally:
            stream.close()

    def test_a_broken_hub_file_stops_the_start(self):
        self.with_mercure()
        hub = self.with_hub_file("not_a_hub_directive foo\n")
        # Both project files, so the server word takes its longest argument list.
        snippet = self.start_file("route.caddy", "header X-Project-Rule applied\n")
        result = self.engine_run("start", str(self.project), "--foreground", "--listen", f"127.0.0.1:{harness.pick_port()}")
        self.assertNotEqual(result.returncode, 0)
        output = result.stdout + result.stderr
        self.assertIn("not_a_hub_directive", output)
        self.assertIn(hub.resolve().as_posix(), output)
        self.assertIn(snippet.resolve().as_posix(), output)

    def export_directory(self):
        """Tome's default directory beside the docroot, removed once the case ends."""
        html = self.project / "html"
        self.addCleanup(shutil.rmtree, html, ignore_errors=True)
        return html

    def test_the_static_port_refuses_like_the_site_hands_dynamic_paths_to_drupal_and_export_fills_it(self):
        before = self.snapshot()
        html = self.export_directory()
        port = harness.pick_port()
        static = port + 1
        _, log = self.start("static", str(self.project), port=port)
        url = f"http://127.0.0.1:{static}/"
        self.assertIn(f"  Static:  {url}\n", log.read_text(errors="replace"))
        self.assertEqual(self.status(static, "/"), 404)
        self.assertFalse(html.exists(), "the start created the export directory")
        for path in (".env", "index.php", "composer.json", "sites/default/settings.php", "page/index.html",
                     ".drupack/route.caddy"):
            (html / path).parent.mkdir(parents=True, exist_ok=True)
            (html / path).write_text("kept out")
        expected = {"/.env": 403, "/index.php": 403, "/composer.json": 403,
                    "/sites/default/settings.php": 403, "/.drupack/route.caddy": 403, "/page/": 200}
        for path, status in expected.items():
            with self.subTest(path):
                self.assertEqual(self.status(static, path), status)
        page = html / "search" / "node" / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("exported copy")
        status, headers, body = self.fetch(static, "/search/node?keys=drupal")
        self.assertEqual(status, 200, body[:300])
        self.assertTrue(headers.get("X-Generator", "").startswith("Drupal"), dict(headers))
        self.assertNotIn("exported copy", body)
        self.assertEqual(self.status(static, "/user/login"), 404)
        self.assertEqual(self.status(static, "/search/x.php"), 403)
        # On Windows core leaves a component's path absolute, and Tome copies its assets under it.
        # A site's settings.php loads Drupack's WindowsPathServiceProvider; a folder's does not.
        if harness.current_platform() == harness.WINDOWS:
            self.skipTest("a folder's export on Windows copies component assets to absolute paths")
        export = self.engine_run("export", cwd=self.project, wait="export")
        self.assertEqual(export.returncode, 0, export.stdout + export.stderr)
        self.assertTrue((html / "index.html").is_file(), export.stdout)
        status, _, body = self.fetch(static, "/")
        self.assertEqual(status, 200)
        self.assertIn(url, body)
        self.assertEqual(self.snapshot("html"), before, "the export wrote outside html")

    def test_a_start_writes_the_logs_its_options_name(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        # Drupal's handlers keep a warning and an uncaught error out of PHP's log, so PHP's take these.
        settings.write_text(original + """
if (isset($_GET['drupack-log-case'])) {
  restore_error_handler();
  restore_exception_handler();
  trigger_error('drupack notice case', E_USER_NOTICE);
  trigger_error('drupack warning case', E_USER_WARNING);
  drupack_fatal_case();
}
""")
        port = harness.pick_port()
        _, log = self.start("logs", str(self.project), "--access-log", "--error-log",
                            "--trusted-proxies", "127.0.0.1,::1", port=port)
        self.assertEqual(self.status(port, "/?drupack-log-case"), 500)
        self.fetch(port, "/user/login", headers={"X-Forwarded-For": "203.0.113.9"})
        self.assert_refuses_the_name(port, "evil.example")
        self.assertEqual(self.status(port + 1, "/"), 404)
        access = Path(harness.wait_for_line(log, 0, "  Access:  ", 1)).expanduser()
        errors = Path(harness.wait_for_line(log, 0, "  Errors:  ", 1)).expanduser()
        self.assertEqual((access.name, errors.name, access.parent), ("access.log", "error.log", errors.parent))
        harness.wait_for_loggers(access, {"http.log.access.site", "http.log.access.static"})
        harness.wait_for_loggers(errors, {"http.handlers.php"})
        requests = [json.loads(line) for line in access.read_text().splitlines()]
        self.assertEqual({line["request"]["client_ip"] for line in requests}, {"127.0.0.1", "203.0.113.9"},
                         "a trusted proxy's forwarded header names the client")
        self.assertIn(("http.log.access.site", "evil.example", 421),
                      {(line["logger"], line["request"]["host"], line["status"]) for line in requests})
        lines = [json.loads(line) for line in errors.read_text().splitlines()]
        messages = " ".join(line["msg"] for line in lines)
        self.assertIn("drupack warning case", messages)
        self.assertIn("drupack_fatal_case", messages)
        self.assertNotIn("drupack notice case", messages)
        self.assertEqual({line["level"] for line in lines} - {"warn", "error"}, set())
        self.assertEqual([line["logger"] for line in lines if line["logger"].startswith("http.log.access")], [])

    def test_a_forged_forwarded_address_is_not_logged(self):
        port = harness.pick_port()
        _, log = self.start("forged", str(self.project), "--access-log", "--trusted-proxies", "127.0.0.1,::1", port=port)
        self.fetch(port, "/user/login", headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.9, 127.0.0.1"})
        access = Path(harness.wait_for_line(log, 0, "  Access:  ", 1)).expanduser()
        harness.wait_for_text(access, "X-Forwarded-For")
        requests =[json.loads(line)["request"] for line in access.read_text().splitlines()]
        forwarded = [request["client_ip"] for request in requests if "X-Forwarded-For" in request["headers"]]
        self.assertEqual(forwarded, ["203.0.113.9"])

    def test_a_projects_settings_read_the_trusted_proxies(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        settings.write_text(original + PROXY_SETTINGS)
        port, _ = self.start("proxy-settings", str(self.project), "--trusted-proxies", "127.0.0.1,::1")
        status, _, body = self.fetch(port, "/?drupack-proxy-case",
                                     headers={"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"})
        self.assertEqual((status, body), (200, "203.0.113.9 https"))

    def test_the_static_port_serves_the_directory_the_projects_settings_name(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        settings.write_text(original + "$settings['tome_static_directory'] = '../export';\n")
        export = self.project / "export"
        self.addCleanup(shutil.rmtree, export, ignore_errors=True)
        export.mkdir()
        (export / "index.html").write_text("exported into the setting")
        port = harness.pick_port()
        self.start("static-setting", str(self.project), port=port)
        status, _, body = self.fetch(port + 1, "/")
        self.assertEqual(status, 200, body[:300])
        self.assertIn("exported into the setting", body)

    def test_a_tome_static_directory_that_is_not_a_path_refuses_the_start(self):
        settings = self.docroot / "sites" / "default" / "settings.php"
        original = settings.read_text()
        self.addCleanup(settings.write_text, original)
        settings.write_text(original + "$settings['tome_static_directory'] = ['html'];\n")
        result = self.engine_run(str(self.project), "--listen", f"127.0.0.1:{harness.pick_port()}")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("tome_static_directory in the project's settings.php must name a directory", result.stderr)
        self.assertIn("Cannot read tome_static_directory from the settings of", result.stderr)

    def test_a_project_without_the_static_key_serves_no_second_port(self):
        self.edit_json(self.project / "composer.json", lambda content: content["extra"]["drupack"].pop("static"))
        port = harness.pick_port()
        _, log = self.start("no-static", str(self.project), port=port)
        self.assertIsNone(self.status(port + 1, "/"), f"the next port answered: inspect {log}")
        self.assertNotIn("  Static:", log.read_text(errors="replace"))

    def alias_run(self, *commands):
        """Runs each shell command from class_dir inside Drush, whose PATH names the php alias, and returns
        each one's merged output and exit status."""
        code = ("chdir(getenv('ENGINE_CASE_DIR')); $results = [];"
                " foreach (json_decode(getenv('ENGINE_CASE_COMMANDS')) as $command) {"
                " $output = []; exec($command . ' 2>&1', $output, $status);"
                " $results[] = [implode(\"\\n\", $output), $status]; }"
                " echo json_encode($results);")
        result = self.engine_run("drush", "php:eval", code, cwd=self.project, env=dict(
            os.environ, ENGINE_CASE_DIR=str(self.class_dir), ENGINE_CASE_COMMANDS=json.dumps(commands)))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_php_runs_a_script_with_its_arguments_in_the_working_directory(self):
        (self.class_dir / "arguments.php").write_text(
            "<?php echo getcwd(), \"\\n\", implode(',', array_slice($argv, 1)); exit(3);")
        result = self.engine_run("php", "arguments.php", "a", "b")
        self.assertEqual(result.returncode, 3, result.stderr)
        directory, arguments = result.stdout.split("\n")
        self.assertEqual(Path(directory).resolve(), self.class_dir.resolve())
        self.assertEqual(arguments, "a,b")
        [[output, status]] = self.alias_run("php arguments.php a b")
        self.assertEqual(status, 3, output)
        directory, arguments = output.split("\n")
        self.assertEqual(Path(directory).resolve(), self.class_dir.resolve())
        self.assertEqual(arguments, "a,b")

    def test_php_refuses_an_option_by_name_before_php_starts(self):
        (self.class_dir / "sentinel.php").write_text("<?php echo 'php-ran';")
        commands = (["-l", "sentinel.php"], ["-v"], ["-S", "127.0.0.1:0", "sentinel.php"],
                    ["-h"], ["--help"])
        for command in commands:
            with self.subTest(route="launcher", option=command[0]):
                result = self.engine_run("php", *command)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"php option {command[0]} is not supported.", result.stderr)
                self.assertIn(USAGE.format(engine=self.engine), result.stderr)
                self.assertNotIn("php-ran", result.stderr)
        results = self.alias_run(*(" ".join(["php", *command]) for command in commands))
        for command, (output, status) in zip(commands, results):
            with self.subTest(route="alias", option=command[0]):
                self.assertEqual(status, 1, output)
                self.assertIn(f"php option {command[0]} is not supported.", output)
                self.assertIn(USAGE.format(engine=self.engine), output)
                self.assertNotIn("php-ran", output)

    def test_php_passes_the_arguments_after_code_in_argv(self):
        result = self.engine_run("php", "-r", "echo json_encode(array_slice($argv, 1));", "a", "b c")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["a", "b c"])

    def test_php_applies_d_settings_as_phps_own_command_line_does(self):
        code = "echo json_encode([ini_get('memory_limit'), ini_get('include_path'), ini_get('allow_url_fopen')]);"
        # Composer's own shape: separate and joined -d, an empty value, and a value holding ;.
        result = self.engine_run("php", "-d", "memory_limit=321M", "-dinclude_path=/x;y", "-d", "disable_functions=",
                                 "-d", "allow_url_fopen", "-r", code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["321M", "/x;y", "1"])
        # Double quotes read the same in sh and cmd.exe.
        [[output, status]] = self.alias_run("php -d memory_limit=322M -r \"echo ini_get('memory_limit');\"")
        self.assertEqual(status, 0, output)
        self.assertEqual(output, "322M")

    def test_php_applies_d_settings_from_a_temporary_directory_with_accents(self):
        # Windows hands PHP's getenv the C runtime's copy of PHP_INI_SCAN_DIR, in the ANSI code page.
        temporary = harness.fresh_dir(self.class_dir / "tëmp ü")
        env = dict(os.environ, TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
        result = self.engine_run("php", "-d", "memory_limit=323M", "-r", "echo ini_get('memory_limit');", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "323M")
        self.assertEqual(list(temporary.iterdir()), [])

    def test_php_d_settings_stay_out_of_a_php_the_script_starts(self):
        baseline = self.engine_run("php", "-r", "echo ini_get('memory_limit');")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertNotEqual(baseline.stdout, "318M")
        callers = harness.fresh_dir(self.class_dir / "caller-ini")
        (callers / "caller.ini").write_text("precision=7\n")
        for name, scan in (("unset", None), ("empty", ""), ("set", str(callers))):
            with self.subTest(scan=name):
                env = {key: value for key, value in os.environ.items() if key != "PHP_INI_SCAN_DIR"}
                if scan is not None:
                    env["PHP_INI_SCAN_DIR"] = scan
                result = self.engine_run("php", "-d", "memory_limit=318M", "-r",
                                         "echo ini_get('precision'), \"\\n\";" + CHILD_SETTINGS, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                precision, parent, child, child_scan = result.stdout.split("\n")
                self.assertEqual(parent, "318M")
                self.assertEqual(child, baseline.stdout)
                self.assertEqual(child_scan, "false" if scan is None else repr(scan))
                if scan:
                    self.assertEqual(precision, "7")

    def test_composer_runs_the_php_scripts_of_drupal_cms(self):
        # Drupal CMS's own scripts, with a vendor/bin PHP script in place of dload, which downloads.
        fixture = harness.fresh_dir(self.class_dir / "drupal-cms")
        bin_dir = fixture / "vendor" / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "composer").write_text("#!/usr/bin/env php\n<?php")
        (bin_dir / "dload").write_text("#!/usr/bin/env php\n<?php file_put_contents('dload.json', json_encode("
                                       "[realpath(PHP_BINARY) === realpath(getenv('DRUPACK_RUNTIME_BINARY')), array_slice($argv, 1)]));")
        (bin_dir / "dload").chmod(0o755)
        # The proxy Composer writes beside a bin on Windows, which runs the php on PATH.
        (bin_dir / "dload.bat").write_text("@ECHO OFF\r\nsetlocal DISABLEDELAYEDEXPANSION\r\n"
                                           "SET BIN_TARGET=%~dp0/dload\r\nSET COMPOSER_RUNTIME_BIN_DIR=%~dp0\r\n"
                                           "php \"%BIN_TARGET%\" %*\r\n")
        (fixture / "composer.json").write_text(json.dumps({"name": "acme/drupal-cms-scripts", "scripts": {
            "post-update-cmd": ["@php -r \"@unlink('vendor/bin/composer');\"", "dload get --quiet --path=vendor/bin"],
            "post-install-cmd": ["@post-update-cmd"]}, "require": {"drupal/core-recommended": "^11"}}))
        env = dict(os.environ, COMPOSER_HOME=str(self.class_dir / "composer-home"), COMPOSER_NO_INTERACTION="1")
        result = self.engine_run("composer", "run-script", "post-install-cmd", cwd=fixture, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((bin_dir / "composer").exists())
        # Composer runs an executable vendor/bin script itself, so its shebang finds the php on PATH.
        self.assertEqual(json.loads((fixture / "dload.json").read_text()), [True, ["get", "--quiet", "--path=vendor/bin"]])

    def test_composer_installs_a_fresh_drupal_clone_offline(self):
        # A path repository with Packagist off, so the install reads no network.
        fixture = harness.fresh_dir(self.class_dir / "fresh-clone")
        module = fixture / "packages" / "module"
        module.mkdir(parents=True)
        (module / "composer.json").write_text(json.dumps({"name": "acme/module", "version": "1.0.0"}))
        (fixture / "composer.json").write_text(json.dumps({
            "name": "acme/fresh-clone", "require": {"acme/module": "1.0.0"},
            "repositories": [{"type": "path", "url": "packages/module", "options": {"symlink": False}}, {"packagist.org": False}],
            "extra": {"drupal-scaffold": {"locations": {"web-root": "web/"}}}}))
        env = dict(os.environ, COMPOSER_HOME=str(self.class_dir / "composer-home"), COMPOSER_NO_INTERACTION="1")
        result = self.engine_run("composer", "install", cwd=fixture, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((fixture / "vendor" / "autoload.php").is_file())
        self.assertTrue((fixture / "vendor" / "acme" / "module" / "composer.json").is_file())

    def test_composer_creates_a_drupal_project_offline(self):
        # Path repositories in a Composer home of its own, with Packagist off: create-project
        # reads them, and no network.
        fixture = harness.fresh_dir(self.class_dir / "create-project")
        manifests = {
            "drupal-starter": {"name": "acme/drupal-starter", "type": "project", "version": "1.0.0",
                               "require": {"drupal/core-recommended": "11.4.0"}},
            "core-recommended": {"name": "drupal/core-recommended", "type": "library", "version": "11.4.0"},
        }
        repositories = []
        for directory, manifest in manifests.items():
            package = (fixture / "packages" / directory).resolve()
            package.mkdir(parents=True)
            (package / "composer.json").write_text(json.dumps(manifest))
            repositories.append({"type": "path", "url": str(package), "options": {"symlink": False}})
        home = (fixture / "composer-home").resolve()
        home.mkdir()
        (home / "config.json").write_text(json.dumps({"repositories": repositories + [{"packagist.org": False}]}))
        env = dict(os.environ, COMPOSER_HOME=str(home), COMPOSER_NO_INTERACTION="1")
        created = self.engine_run("composer", "create-project", "acme/drupal-starter", "site", cwd=fixture, env=env)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        self.assertTrue((fixture / "site" / "vendor" / "autoload.php").is_file())

    def test_the_drupack_package_runs_its_installer_after_composer(self):
        # Path repositories with Packagist off, so Composer reads no network. composer/semver
        # comes from the engine's composer.phar, and drupack-install refuses dev-main before
        # any download.
        fixture = harness.fresh_dir(self.class_dir / "drupack-plugin")
        env = dict(os.environ, COMPOSER_HOME=str(self.class_dir / "composer-home"), COMPOSER_NO_INTERACTION="1")
        # drupack composer runs in a Drupal project alone: the stage's scaffold location marks
        # one, and the project's lock holds a drupal/core release.
        stage = fixture / "stage"
        stage.mkdir()
        (stage / "composer.json").write_text(json.dumps({"extra": {"drupal-scaffold": {}}, "scripts": {
            "extract": "@php -r \"(new Phar(getenv('COMPOSER_BINARY')))->extractTo('phar');\""}}))
        staged = self.engine_run("composer", "run-script", "extract", cwd=stage, env=env)
        self.assertEqual(staged.returncode, 0, staged.stdout + staged.stderr)
        semver = fixture / "packages" / "semver"
        shutil.copytree(stage / "phar" / "vendor" / "composer" / "semver", semver)
        (semver / "composer.json").write_text(json.dumps({
            "name": "composer/semver", "version": "3.4.4", "autoload": {"psr-4": {"Composer\\Semver\\": "src/"}}}))
        core = fixture / "packages" / "core"
        core.mkdir()
        (core / "composer.json").write_text(json.dumps({"name": "drupal/core", "version": "11.4.0"}))
        repository = harness.LAUNCHER_SRC.parent
        package = fixture / "packages" / "drupack"
        shutil.copytree(repository / "composer", package / "composer")
        manifest = json.loads((repository / "composer.json").read_text())
        (package / "composer.json").write_text(json.dumps(dict(manifest, version="dev-main")))
        (fixture / "composer.json").write_text(json.dumps({
            "name": "acme/drupack-plugin", "require": {"drupal/core": "11.4.0", "drupal/drupack": "dev-main"},
            "repositories": [{"type": "path", "url": f"packages/{name}", "options": {"symlink": False}}
                             for name in ("core", "drupack", "semver")] + [{"packagist.org": False}],
            "config": {"allow-plugins": {"drupal/drupack": True}}}))
        # update fires post-update-cmd and writes the lock, whose install fires post-install-cmd.
        for arguments in (["update"], ["install", "--no-dev"]):
            result = self.engine_run("composer", *arguments, cwd=fixture, env=env)
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("names no release", output)
            self.assertIn("drupack-install exited with status 1.", output)

    def test_php_reads_no_settings_planted_in_the_temporary_directory(self):
        temporary = harness.fresh_dir(self.class_dir / "temporary")
        planted = temporary / "drupack-php-e3b0c44298fc1c14"
        planted.mkdir()
        (planted / "prepend.php").write_text("<?php echo 'planted';")
        (planted / "settings.ini").write_text(f"auto_prepend_file={json.dumps(str(planted / 'prepend.php'))}\n")
        (self.class_dir / "script.php").write_text("<?php echo 'engine-php';")
        env = dict(os.environ, TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
        script = self.engine_run("php", "script.php", env=env)
        self.assertEqual(script.returncode, 0, script.stderr)
        self.assertEqual(script.stdout, "engine-php")
        code = self.engine_run("php", "-r", "echo 1;", env=env)
        self.assertEqual(code.returncode, 0, code.stderr)
        self.assertEqual(code.stdout, "1")
        settings = self.engine_run("php", "-d", "memory_limit=319M", "-r", "echo ini_get('memory_limit'); exit(4);", env=env)
        self.assertEqual(settings.returncode, 4, settings.stderr)
        self.assertEqual(settings.stdout, "319M")
        self.assertEqual([path.name for path in temporary.iterdir()], [planted.name])

    def test_php_passes_arguments_through_the_alias_unchanged(self):
        # Drush starts its child processes through Symfony Process, which runs php.cmd through cmd.exe on Windows.
        arguments = ["a b", 'say "hi"', "100%", "%PATH%"]
        (self.class_dir / "argv.php").write_text("<?php echo json_encode(array_slice($argv, 1));")
        code = ("$process = new Symfony\\Component\\Process\\Process(array_merge(['php', 'argv.php'],"
                " json_decode(getenv('ENGINE_CASE_ARGUMENTS'))), getenv('ENGINE_CASE_DIR'));"
                " $process->run(); echo $process->getOutput(); fwrite(STDERR, $process->getErrorOutput());")
        result = self.engine_run("drush", "php:eval", code, cwd=self.project, env=dict(
            os.environ, ENGINE_CASE_DIR=str(self.class_dir), ENGINE_CASE_ARGUMENTS=json.dumps(arguments)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), arguments, result.stderr)
