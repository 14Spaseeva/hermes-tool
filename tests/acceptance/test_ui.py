"""Acceptance: `hermes ui`, the local release UI (S9, ADR 0009, proposal 0001).

Each test starts `hermes ui --port 0` on a fresh base fixture and drives its JSON API the way
the page does. The page itself is checked by hand in a browser.
"""

import json
import re
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tests.support.gitenv import build_fixture, git, run_cli, start_cli


class _Ui(unittest.TestCase):
    ARGS: tuple = ()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.repo = build_fixture("base", tmp / "fx")
        self.out = tmp / "out"
        self.out.mkdir()
        self.server = None

    def tearDown(self):
        if self.server is not None:
            self.server.terminate()
            self.server.communicate(timeout=10)
        self._tmp.cleanup()

    def start(self, *args):
        self.server = start_cli(self.repo, "ui", "--port", "0", *self.ARGS, *args,
                                env={"OUT": str(self.out)})
        url = self.server.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            self.server.terminate()  # reading stderr waits for the process to end
            self.fail(f"no URL on stdout: {url!r}; stderr: {self.server.communicate(timeout=10)[1]}")
        self.base, _, self.token = url.partition("/?token=")
        return url

    def use(self, body: str):
        (self.repo / ".hermes").mkdir(exist_ok=True)
        (self.repo / ".hermes" / "pipeline.toml").write_text("schema = 1\n" + body, encoding="utf-8")
        git(self.repo, "add", ".hermes")
        git(self.repo, "commit", "-q", "-m", "chore: release pipeline config")

    def call(self, method, path, body=None, *, token=True, headers=None):
        headers = dict(headers or {})
        if token:
            headers["X-Hermes-Token"] = self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, _decode(response)
        except urllib.error.HTTPError as error:
            return error.code, _decode(error)

    def events(self, run_id):
        """The run's server-sent events, until the stream ends."""
        url = f"{self.base}/api/runs/{run_id}/events?token={self.token}"
        found, kind = [], None
        with urllib.request.urlopen(url, timeout=60) as stream:
            self.assertEqual(stream.headers.get_content_type(), "text/event-stream")
            for raw in stream:
                line = raw.decode().rstrip("\n")
                if line.startswith("event: "):
                    kind = line[len("event: "):]
                elif line.startswith("data: "):
                    found.append((kind, json.loads(line[len("data: "):])))
        return found

    def release(self, component="core", **extra):
        body = {"component": component, **extra} if component else extra
        status, started = self.call("POST", "/api/runs", body)
        self.assertEqual(status, 202, started)
        events = self.events(started["id"])
        self.assertEqual(events[-1][0], "done")
        return started, events, events[-1][1]

    def tags(self):
        return git(self.repo, "tag", "--list", "core/*").split()


def _decode(response):
    text = response.read().decode()
    if response.headers.get_content_type() == "application/json":
        return json.loads(text)
    return text


class Server(_Ui):
    def test_prints_a_localhost_url_with_a_token(self):
        url = self.start()
        self.assertGreaterEqual(len(self.token), 20)
        status, page = self.call("GET", "/?token=" + self.token, token=False)
        self.assertEqual(status, 200)
        self.assertIn("<title>hermes</title>", page)
        self.assertIn(url.partition("?")[0], url)

    def test_every_request_needs_the_token(self):
        self.start()
        for method, path in (("GET", "/"), ("GET", "/api/status"), ("POST", "/api/preview"),
                             ("POST", "/api/runs"), ("GET", "/api/runs")):
            with self.subTest(path=path):
                status, body = self.call(method, path, {"component": "core"}
                                         if method == "POST" else None, token=False)
                self.assertEqual(status, 401)
        status, _ = self.call("GET", "/api/status", headers={"X-Hermes-Token": "wrong"}, token=False)
        self.assertEqual(status, 401)
        self.assertNotIn("core/v2.0.0", self.tags())

    def test_the_health_check_needs_no_token(self):
        self.start()
        self.assertEqual(self.call("GET", "/healthz", token=False), (200, "ok\n"))

    def test_the_page_loads_its_built_assets_without_the_token(self):
        # The page is a Vite build (ADR 0011). <script> and <link> tags can't send the token
        # header, and the files hold code only, no repository data.
        self.start()
        _, page = self.call("GET", "/?token=" + self.token, token=False)
        assets = re.findall(r'(?:src|href)="\.?(/assets/[^"]+)"', page)
        self.assertTrue(any(a.endswith(".js") for a in assets), page)
        self.assertTrue(any(a.endswith(".css") for a in assets), page)
        for path in assets:
            with self.subTest(path=path):
                with urllib.request.urlopen(self.base + path, timeout=60) as response:
                    self.assertEqual(response.status, 200)
                    expected = "text/javascript" if path.endswith(".js") else "text/css"
                    self.assertEqual(response.headers.get_content_type(), expected)
                    body = response.read().decode()
                # Files the CSS loads (fonts, images) must be served too.
                for ref in re.findall(r'url\(["\']?([^)"\']+)', body) if path.endswith(".css") else []:
                    if ref.startswith(("data:", "#")):
                        continue
                    with self.subTest(url=ref):
                        self.assertEqual(self.call("GET", "/assets/" + ref.removeprefix("./"),
                                                   token=False)[0], 200)

    def test_the_build_holds_only_files_the_server_serves(self):
        # The server serves JS and CSS only (ADR 0011). A build that also emits a font, image
        # or source map would leave the page with 404s.
        assets = Path(__file__).resolve().parents[2] / "hermes" / "ui" / "static" / "assets"
        names = [p.name for p in assets.iterdir()]
        self.assertTrue(names)
        self.assertEqual([n for n in names if not n.endswith((".js", ".css"))], [])

    def test_only_built_assets_are_served_without_the_token(self):
        self.start()
        self.assertEqual(self.call("GET", "/assets/missing.js", token=False)[0], 404)
        for path in ("/assets/../server.py", "/assets/..%2Fserver.py", "/assets/x/y.js",
                     "/static/index.html", "/server.py"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path, token=False)[0], 401)
        # Only GET: a POST to an asset still needs the token.
        _, page = self.call("GET", "/?token=" + self.token, token=False)
        script = re.search(r'src="\.?(/assets/[^"]+\.js)"', page)[1]
        self.assertEqual(self.call("POST", script, {}, token=False)[0], 401)

    def test_a_post_from_another_website_is_refused(self):
        self.start()
        status, body = self.call("POST", "/api/runs", {"component": "core"},
                                 headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertIn("origin", body["error"])
        self.assertNotIn("core/v2.0.0", self.tags())

    def test_the_token_can_be_given_in_the_environment(self):
        # For a container: the token is set where the service is deployed, not read from logs.
        self.server = start_cli(self.repo, "ui", "--port", "0", env={"HERMES_UI_TOKEN": "s3cret-token-of-20-chars"})
        url = self.server.stdout.readline().strip()
        self.assertTrue(url.endswith("/?token=s3cret-token-of-20-chars"), url)

    def test_a_short_token_in_the_environment_is_a_usage_error(self):
        result = run_cli(self.repo, "ui", "--port", "0", env={"HERMES_UI_TOKEN": "short"})
        self.assertEqual(result.code, 2)
        self.assertIn("HERMES_UI_TOKEN", result.stderr)

    def test_outside_a_repository_is_a_usage_error(self):
        result = run_cli(self.repo.parent, "ui", "--port", "0")
        self.assertEqual(result.code, 2)


class Dashboard(_Ui):
    def test_status_is_hermes_status_json(self):
        self.start()
        status, body = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        expected = json.loads(run_cli(self.repo, "status", "--json").stdout)
        self.assertEqual({k: body[k] for k in expected}, expected)
        self.assertEqual(body["repository"], self.repo.name)
        self.assertIsNone(body["repository_url"])  # the fixture has no remote
        self.assertIsNone(body["commit_url"])
        self.assertFalse(body["read_only"])

    def test_the_repository_links_to_its_web_page(self):
        git(self.repo, "remote", "add", "origin", "git@github.com:14Spaseeva/fixture-pipeline.git")
        self.start()
        _, body = self.call("GET", "/api/status")
        self.assertEqual(body["repository_url"], "https://github.com/14Spaseeva/fixture-pipeline")
        self.assertEqual(body["commit_url"], "https://github.com/14Spaseeva/fixture-pipeline/commit/{hash}")


class Preview(_Ui):
    def test_preview_shows_the_changelog_and_every_step_and_changes_nothing(self):
        self.start()
        status, body = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["outcome"], body["tag"]), ("would_create", "core/v2.0.0"))
        self.assertTrue(body["changelog"].startswith("## core 2.0.0\n"))
        self.assertEqual([s["name"] for s in body["steps"]],
                         ["check-shallow", "check-tree", "check-identity", "plan", "tag"])
        self.assertNotIn("core/v2.0.0", self.tags())

    def test_preview_shows_the_repository_steps_commands(self):
        self.use('[[step]]\nname = "announce"\nstage = "notify"\nrun = "echo released {tag}"\n')
        self.start()
        _, body = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual(body["steps"][-1],
                         {"stage": "notify", "name": "announce", "status": "passed",
                          "summary": "would run: echo released core/v2.0.0"})

    def test_a_failed_preview_still_shows_the_changelog(self):
        # The plan worked it out before a later step failed: the reader needs both.
        self.use('[[step]]\nname = "gate"\nstage = "verify"\npreview = "exit 1"\nrun = "true"\n')
        self.start()
        _, body = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual((body["outcome"], body["failed_step"]), ("failed", "gate"))
        self.assertTrue(body["changelog"].startswith("## core 2.0.0\n"), body["changelog"])

    def test_nothing_to_release(self):
        git(self.repo, "tag", "-a", "-m", "web", "web/v9.9.9")
        self.start()
        _, body = self.call("POST", "/api/preview", {"component": "web"})
        self.assertEqual(body["outcome"], "already_released")
        self.assertIsNone(body["changelog"])

    def test_unknown_component(self):
        self.start()
        status, body = self.call("POST", "/api/preview", {"component": "nope"})
        self.assertEqual(status, 404)
        self.assertIn("nope", body["error"])

    def test_a_bad_request(self):
        self.start()
        for body in (None, {"component": 3}, {}):
            with self.subTest(body=body):
                self.assertEqual(self.call("POST", "/api/preview", body)[0], 400)

    def test_a_broken_config_is_reported(self):
        self.use('[[step]]\nname = "x"\nstage = "nowhere"\nrun = "true"\n')
        self.start()
        status, body = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual(status, 400)
        self.assertIn(".hermes/pipeline.toml", body["error"])


class OneClickRelease(_Ui):
    def test_release_streams_each_step_and_creates_the_tag(self):
        self.start()
        started, events, done = self.release()
        self.assertEqual(started["component"], "core")
        self.assertEqual((done["outcome"], done["tag"]), ("created", "core/v2.0.0"))
        self.assertIn(("step", {"stage": "tag", "name": "tag", "status": "running", "summary": ""}), events)
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        self.assertIn(("step", {"stage": "tag", "name": "tag", "status": "passed",
                                "summary": f"created tag core/v2.0.0 at {head}"}), events)
        self.assertIn("core/v2.0.0", self.tags())
        # The same run, afterwards: the page can be reloaded mid-run or after it.
        status, run = self.call("GET", f"/api/runs/{started['id']}")
        self.assertEqual((status, run["state"], run["result"]), (200, "done", done))
        self.assertEqual(self.events(started["id"]), events)

    def test_clicking_release_again_is_already_released(self):
        self.start()
        self.release()
        _, _, done = self.release()
        self.assertEqual(done["outcome"], "already_released")

    def test_a_refused_release_is_a_failed_run(self):
        self.start()
        (self.repo / "components" / "core" / "dirty.txt").write_text("x")
        git(self.repo, "add", "components/core/dirty.txt")
        _, _, done = self.release()
        self.assertEqual((done["outcome"], done["failed_step"]), ("failed", "check-tree"))
        self.assertIn("components/core/dirty.txt", done["message"])
        self.assertNotIn("core/v2.0.0", self.tags())

    def test_one_run_at_a_time(self):
        self.use(
            '[[step]]\nname = "wait"\nstage = "verify"\ntimeout = "60s"\n'
            'run = \'while [ ! -f "$OUT/go" ]; do sleep 0.1; done\'\n'
        )
        self.start()
        status, first = self.call("POST", "/api/runs", {"component": "core"})
        self.assertEqual(status, 202)
        status, body = self.call("POST", "/api/runs", {"component": "web"})
        self.assertEqual(status, 409)
        self.assertIn(first["id"], body["error"])
        (self.out / "go").touch()
        self.assertEqual(self.events(first["id"])[-1][1]["outcome"], "created")

    def test_history_lists_the_release(self):
        self.start()
        self.release()
        status, body = self.call("GET", "/api/runs")
        self.assertEqual(status, 200)
        [run] = body["runs"]
        self.assertEqual((run["component"], run["tag"], run["status"]), ("core", "core/v2.0.0", "passed"))
        self.assertIn("tag", run["passed"])

    def test_unknown_run(self):
        self.start()
        self.assertEqual(self.call("GET", "/api/runs/nope")[0], 404)
        self.assertEqual(self.call("POST", "/api/runs/nope/retry")[0], 404)


class DryRun(_Ui):
    """The UI's "Dry run" switch: the whole pipeline in preview mode, streamed like a run."""

    def test_a_dry_run_streams_every_step_and_changes_nothing(self):
        self.start()
        started, events, done = self.release(dry_run=True)
        self.assertEqual((done["outcome"], done["tag"], done["dry_run"]), ("would_create", "core/v2.0.0", True))
        self.assertIn(("step", {"stage": "tag", "name": "tag", "status": "running", "summary": ""}), events)
        self.assertTrue(done["changelog"].startswith("## core 2.0.0\n"))
        self.assertNotIn("core/v2.0.0", self.tags())
        self.assertEqual(self.call("GET", "/api/runs")[1]["runs"], [])  # no run record

    def test_a_dry_run_shows_where_a_release_would_fail(self):
        self.use('[[step]]\nname = "gate"\nstage = "publish"\npreview = "exit 1"\nrun = "true"\n')
        self.start()
        _, events, done = self.release(dry_run=True)
        self.assertEqual((done["outcome"], done["failed_step"]), ("failed", "gate"))
        self.assertIn(("step", {"stage": "publish", "name": "gate", "status": "failed",
                                "summary": "step gate failed (exit 1)"}), events)

    def test_release_all_as_a_dry_run(self):
        self.start()
        _, events, done = self.release(component=None, all=True, dry_run=True)
        self.assertEqual(done["message"], "would release 3 components; 1 has nothing to release")
        self.assertEqual([e["component"] for k, e in events if k == "component"], ["agent", "cli", "core", "web"])
        self.assertEqual(set(git(self.repo, "tag", "--points-at", "HEAD").split()), set())

    def test_dry_run_must_be_true_or_false(self):
        self.start()
        self.assertEqual(self.call("POST", "/api/runs", {"component": "core", "dry_run": "yes"})[0], 400)


class ReleaseAll(_Ui):
    """"Release all" (proposal 0001): one run per component, in name order, one stream."""

    def test_preview_all(self):
        self.start()
        status, body = self.call("POST", "/api/preview", {"all": True})
        self.assertEqual(status, 200, body)
        self.assertEqual([(r["component"], r["outcome"]) for r in body["runs"]],
                         [("agent", "would_create"), ("cli", "would_create"), ("core", "would_create"),
                          ("web", "nothing_to_release")])
        self.assertEqual(body["message"], "would release 3 components; 1 has nothing to release")
        self.assertTrue(body["runs"][2]["changelog"].startswith("## core 2.0.0\n"))
        self.assertNotIn("core/v2.0.0", self.tags())

    def test_release_all_streams_each_component(self):
        self.start()
        started, events, done = self.release(component=None, all=True)
        self.assertEqual(started["component"], "all")
        self.assertEqual(done["outcome"], "passed")
        self.assertEqual(done["message"], "released 3 components; 1 has nothing to release")
        self.assertEqual([e["component"] for k, e in events if k == "component"], ["agent", "cli", "core", "web"])
        self.assertIn(("step", {"component": "cli", "stage": "tag", "name": "tag", "status": "running",
                                "summary": ""}), events)
        tags = set(git(self.repo, "tag", "--points-at", "HEAD").split())
        self.assertEqual(tags, {"agent/v0.1.0", "cli/v3.0.0", "core/v2.0.0"})

    def test_all_or_a_component(self):
        self.start()
        self.assertEqual(self.call("POST", "/api/preview", {"all": True, "component": "core"})[0], 400)
        self.assertEqual(self.call("POST", "/api/runs", {"all": "yes"})[0], 400)


class Retry(_Ui):
    def test_retry_after_a_failed_publish_runs_only_what_is_left(self):
        self.use(
            '[[step]]\nname = "upload"\nstage = "publish"\n'
            'run = \'echo x >> "$OUT/upload.count"; test -f "$OUT/fixed"\'\n'
        )
        self.start()
        first, _, done = self.release()
        self.assertEqual((done["outcome"], done["failed_step"]), ("failed", "upload"))
        (self.out / "fixed").touch()
        status, again = self.call("POST", f"/api/runs/{first['id']}/retry")
        self.assertEqual((status, again["component"]), (202, "core"))
        done = self.events(again["id"])[-1][1]
        self.assertEqual(done["outcome"], "created")
        self.assertIn("core/v2.0.0", self.tags())
        self.assertEqual(len((self.out / "upload.count").read_text().splitlines()), 2)


class ReadOnly(_Ui):
    """`--read-only`: previews only, for a server others can reach (staging, S9b)."""

    ARGS = ("--read-only",)

    def test_dry_runs_work_on_a_read_only_server(self):
        self.start()
        _, _, done = self.release(dry_run=True)
        self.assertEqual(done["outcome"], "would_create")

    def test_previews_work_and_releases_are_refused(self):
        self.start()
        self.assertEqual(self.call("POST", "/api/preview", {"component": "core"})[0], 200)
        status, body = self.call("POST", "/api/runs", {"component": "core"})
        self.assertEqual(status, 403)
        self.assertIn("read-only", body["error"])
        self.assertTrue(self.call("GET", "/api/status")[1]["read_only"])
        self.assertNotIn("core/v2.0.0", self.tags())


if __name__ == "__main__":
    unittest.main()
