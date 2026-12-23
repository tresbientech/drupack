"""A start whose address is already taken: the handover to its own running site, and the
refusals when it cannot hand over. A serving start holds a lease over its Site data, so
these cases prove what a second start does without ever binding the default port.
"""

import http.server
import os
import socket
import threading

import harness
import stop_cases

ADMIN_USER = "handover-admin"
ADMIN_PASSWORD = "Handover.test.password.2026"


CONSOLE_OWNED = "--console-owned"


def _console_env(directory):
    """The environment a Windows file manager's double-click produces, with a recorder posing
    as the browser opener first on PATH. A start gives CONSOLE_OWNED to say a person is
    watching, with no terminal.
    """
    script, recorded = harness.install_recorder(directory)
    env = dict(
        os.environ,
        PATH=f"{script.parent}{os.pathsep}{os.environ.get('PATH', '')}",
    )
    return env, recorded


class _AnswersEverything(http.server.BaseHTTPRequestHandler):
    """Poses as a Drupack server: 204 for any request, the answer the identity route gave."""

    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *arguments):
        pass


class HandoverCases(harness.ConformanceCase):
    PLATFORMS = (harness.LINUX, harness.MACOS)

    def setUp(self):
        super().setUp()
        self.data = self.case_dir / "data"

    def test_a_start_whose_site_already_serves_opens_the_browser(self):
        env, recorded = _console_env(self.case_dir / "recorder")
        site = harness.Site(harness.BINARY, self.case_dir / "serving")
        site.start(self.data, "--admin-user", ADMIN_USER, "--admin-password", ADMIN_PASSWORD)
        try:
            second = harness.run(
                [str(harness.BINARY), CONSOLE_OWNED, "--data-dir", str(self.data),
                 "--listen", f"127.0.0.1:{site.port}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["start"].seconds, env=env,
            )
            self.assertEqual(second.returncode, 0, f"the handover exited non-zero: {second.stderr}")
            self.assertIn("already serving this Site data", second.stdout)

            opened = harness.wait_for_recorded_url(recorded, harness.WAITS["browser_open"].seconds)
            self.assertIn("/user/reset/1/", opened)
            self.assertIn("destination=/admin/dashboard", opened)
            self.assertEqual(site.fetch("/user/login")[0], 200, "the running site stopped answering")
        finally:
            site.stop()

    def test_a_handover_that_mints_no_link_opens_the_url(self):
        # A blocked administrator leaves no link, so the hand-over opens the URL it prints.
        env, recorded = _console_env(self.case_dir / "recorder")
        site = harness.Site(harness.BINARY, self.case_dir / "serving")
        site.start(self.data, "--admin-user", ADMIN_USER, "--admin-password", ADMIN_PASSWORD)
        try:
            blocked = harness.run_drush(harness.BINARY, self.case_dir, self.data, "php:eval",
                                      r'\Drupal\user\Entity\User::load(1)->block()->save();')
            self.assertEqual(blocked.returncode, 0, blocked.stderr)
            second = harness.run(
                [str(harness.BINARY), CONSOLE_OWNED, "--data-dir", str(self.data),
                 "--listen", f"127.0.0.1:{site.port}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["start"].seconds, env=env,
            )
            self.assertEqual(second.returncode, 0, f"the handover exited non-zero: {second.stderr}")
            self.assertNotIn("No login link", second.stderr)
            self.assertNotIn("blocked", second.stderr)
            self.assertIn("  Login:   run ", second.stdout)
            self.assertIn(" user:login --name=NAME ", second.stdout)
            self.assertNotIn(harness.LINK_PATH, second.stdout)
            url = next(line.split(None, 1)[1] for line in second.stdout.splitlines() if line.startswith("  URL:"))

            opened = harness.wait_for_recorded_url(recorded, harness.WAITS["browser_open"].seconds)
            self.assertEqual(recorded.read_text().splitlines(), [url], "the handover opened another page than the URL")
            self.assertEqual(opened, url)
        finally:
            site.stop()

    def test_a_listener_that_answers_everything_receives_no_login_link(self):
        """A 204 from the port proves nothing: any local program can answer one.

        This installs a site, stops it, then puts an impostor on the port that site served.
        The start must refuse rather than mint a one-time administrator link and open a
        browser at a listener it never verified.
        """
        env, recorded = _console_env(self.case_dir / "recorder")
        site = harness.Site(harness.BINARY, self.case_dir / "serving")
        site.start(self.data, "--admin-user", ADMIN_USER, "--admin-password", ADMIN_PASSWORD)
        port = site.port
        site.stop()

        impostor = http.server.HTTPServer(("127.0.0.1", port), _AnswersEverything)
        threading.Thread(target=impostor.serve_forever, daemon=True).start()
        try:
            start = harness.run(
                [str(harness.BINARY), CONSOLE_OWNED, "--data-dir", str(self.data), "--listen", f"127.0.0.1:{port}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["refusal"].seconds, env=env,
            )
        finally:
            impostor.shutdown()
        self.assertNotEqual(start.returncode, 0, "a start handed over to a listener it never verified")
        self.assertNotIn("Login:", start.stdout)
        self.assertFalse(recorded.exists(), f"a browser opened at the impostor: {recorded}")


class ServingLeaseCases(harness.ConformanceCase):
    """One server per Site data, whatever address a second start asks for.

    Two FrankenPHP processes over one database and one runtime directory corrupt both, so
    the claim belongs to the Site data. A port probe cannot make it: a second start on
    another port finds that port free, and a listener that answers on the first port
    proves nothing about which site it serves.
    """

    PLATFORMS = (harness.LINUX, harness.MACOS, harness.WINDOWS)

    def setUp(self):
        super().setUp()
        self.data = self.case_dir / "data"

    def test_a_second_start_refuses_on_another_port_and_while_the_first_prepares(self):
        site = harness.Site(harness.BINARY, self.case_dir / "serving")
        site.start(self.data, "--admin-user", ADMIN_USER, "--admin-password", ADMIN_PASSWORD)
        try:
            free = harness.pick_port()
            second = harness.run(
                [str(harness.BINARY), "--data-dir", str(self.data), "--listen", f"127.0.0.1:{free}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["refusal"].seconds,
            )
            self.assertNotEqual(second.returncode, 0, "a second server started on a free port")
            self.assertIn("already serves this Site data", second.stderr)
            # The refusal names where the running server answers, not the port asked for.
            self.assertIn(str(site.port), second.stderr)
            self.assertEqual(site.fetch("/user/login")[0], 200, "the running site stopped answering")
        finally:
            site.stop()
        # A held lease with no stop record is a start that still prepares, on an installed site too.
        (self.data / "stop.json").unlink(missing_ok=True)
        stop_cases.hold_lease(self, self.data)
        env, recorded = _console_env(self.case_dir / "recorder")
        third = harness.run([str(harness.BINARY), CONSOLE_OWNED, "--data-dir", str(self.data)], cwd=self.case_dir,
                            capture_output=True, text=True, timeout=harness.WAITS["refusal"].seconds, env=env)
        self.assertEqual(third.returncode, 1, third.stdout)
        self.assertIn("start is still preparing this Site data", third.stderr)
        self.assertFalse(recorded.exists(), "a browser opened on a site that does not answer")


class TakenPortCases(harness.ConformanceCase):
    PLATFORMS = (harness.LINUX, harness.MACOS, harness.WINDOWS)

    def setUp(self):
        super().setUp()
        self.data = self.case_dir / "data"

    def test_a_port_another_program_holds_stops_the_start(self):
        port = harness.pick_port()
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        try:
            refused = harness.run(
                [str(harness.BINARY), "--data-dir", str(self.data), "--listen", f"127.0.0.1:{port}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["refusal"].seconds,
            )
        finally:
            holder.close()
        self.assertEqual(refused.returncode, 1, "a start on a held port served anyway")
        self.assertIn(f"Another program is listening on 127.0.0.1:{port}", refused.stderr)
        self.assertFalse(
            (self.data / "listener").exists(),
            "a refused start recorded a listener it never served on",
        )
        stop = harness.run([str(harness.BINARY), "stop", "--data-dir", str(self.data)], cwd=self.case_dir,
                           capture_output=True, text=True, timeout=harness.WAITS["stop"].seconds + 30)
        self.assertIn("is not running", stop.stdout)

    def test_a_different_site_on_the_port_stops_the_start(self):
        site = harness.Site(harness.BINARY, self.case_dir / "serving")
        site.start(self.data, "--admin-user", ADMIN_USER, "--admin-password", ADMIN_PASSWORD)
        try:
            other = self.case_dir / "other-data"
            # A person is present, so the lease alone keeps this from becoming a handover:
            # this Site data has no server of its own, and the port belongs to another site.
            refused = harness.run(
                [str(harness.BINARY), CONSOLE_OWNED, "--data-dir", str(other),
                 "--listen", f"127.0.0.1:{site.port}"],
                cwd=self.case_dir, capture_output=True, text=True,
                timeout=harness.WAITS["refusal"].seconds,
            )
            self.assertNotEqual(refused.returncode, 0, "a start served over another site's port")
            self.assertIn(str(site.port), refused.stderr)
            self.assertFalse(
                (other / "listener").exists(),
                "a refused start recorded a listener it never served on",
            )
        finally:
            site.stop()
