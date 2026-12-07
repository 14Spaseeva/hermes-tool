"""Acceptance: the staging start script (S9b, ADR 0009): a full one-click release on a throwaway
fixture, `publish` included, pushes only into the bare `origin` next to it.

The script runs in a Linux container (Render, `docker run ... staging`), so this test is
skipped on Windows.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from tests.support.gitenv import REPO_ROOT, build_fixture, cli_env, git

STAGING = REPO_ROOT / "scripts" / "staging.sh"


@unittest.skipIf(os.name == "nt", "staging runs in a Linux container")
class Staging(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.work = self.tmp / "staging"
        self.server = None

    def start(self, **env_vars):
        # `hermes` on PATH, as in the image: this checkout's package under the test Python.
        shim = self.tmp / "bin"
        shim.mkdir(exist_ok=True)
        (shim / "hermes").write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m hermes "$@"\n')
        (shim / "hermes").chmod(0o755)
        env = cli_env({"PORT": "0", "HERMES_STAGING_DIR": str(self.work), "HOME": str(self.tmp / "home"),
                       "HERMES_UI_TOKEN": "staging-token-0123456789", **env_vars})
        env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
        self.server = subprocess.Popen(["bash", str(STAGING)], env=env, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)
        url = self.server.stdout.readline().strip()
        if not url.startswith("http://0.0.0.0:"):
            self.server.terminate()
            self.fail(f"no URL on stdout: {url!r}; stderr: {self.server.communicate(timeout=10)[1]}")
        self.base = "http://127.0.0.1:" + url.split(":")[2].split("/")[0]

    def tearDown(self):
        if self.server is not None:
            self.server.terminate()
            self.server.communicate(timeout=10)
        self._tmp.cleanup()

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            self.base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"X-Hermes-Token": "staging-token-0123456789", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())

    def origin_tags(self, origin=None):
        origin = origin or self.work / "origin.git"
        return subprocess.run(["git", "-C", str(origin), "tag", "--list", "core/*"],
                              capture_output=True, text=True, check=True).stdout.split()

    def release(self):
        run = self.call("POST", "/api/runs", {"component": "core"})
        with urllib.request.urlopen(f"{self.base}/api/runs/{run['id']}/events?token=staging-token-0123456789",
                                    timeout=60) as stream:
            lines = [line.decode() for line in stream]
        return json.loads(lines[-2][len("data: "):])

    def test_a_full_release_pushes_the_tag_to_the_bare_origin(self):
        self.start()
        with urllib.request.urlopen(self.base + "/healthz", timeout=10) as response:
            self.assertEqual(response.read(), b"ok\n")
        preview = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual(preview["point_of_no_return"], "push-tag")
        self.assertNotIn("core/v2.0.0", self.origin_tags())
        done = self.release()
        self.assertEqual(done["outcome"], "created", done)
        self.assertEqual({s["name"]: s["status"] for s in done["steps"]}["announce"], "passed")
        self.assertIn("core/v2.0.0", self.origin_tags())


@unittest.skipIf(os.name == "nt", "staging runs in a Linux container")
class StagingOnARealRepository(Staging):
    """`HERMES_REPO`: clone that repository (over SSH with `HERMES_SSH_KEY`) instead of the fixture.

    Here the "remote" is a local bare repository, so the clone needs no SSH; the key handling
    is checked by what's on disk and in the steps' environment.
    """

    KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nnot-a-real-key\n-----END OPENSSH PRIVATE KEY-----"

    def setUp(self):
        super().setUp()
        fixture = build_fixture("base", self.tmp / "src")
        (fixture / ".hermes").mkdir()
        (fixture / ".hermes" / "pipeline.toml").write_text(
            'schema = 1\n\n[[step]]\nname = "push"\nstage = "publish"\nirreversible = true\n'
            'run = "git push origin {tag}"\n\n[[step]]\nname = "env"\nstage = "notify"\n'
            'run = \'env > "$OUT/env.txt"\'\n')
        git(fixture, "add", ".hermes")
        git(fixture, "commit", "-q", "-m", "chore: release pipeline")
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "clone", "-q", "--bare", str(fixture), str(self.remote))
        self.out = self.tmp / "out"
        self.out.mkdir()

    def test_releases_the_cloned_repository_and_pushes_to_it(self):
        self.start(HERMES_REPO=str(self.remote), HERMES_SSH_KEY=self.KEY, OUT=str(self.out))
        status = self.call("GET", "/api/status")
        self.assertEqual(status["repository"], "repo")
        done = self.release()
        self.assertEqual(done["outcome"], "created", done)
        self.assertIn("core/v2.0.0", self.origin_tags(self.remote))
        self.assertFalse((self.work / "origin.git").exists())  # no fixture, no local origin

    def test_the_key_is_private_to_the_container_and_hidden_from_steps(self):
        self.start(HERMES_REPO=str(self.remote), HERMES_SSH_KEY=self.KEY.replace("\n", "\\n"),
                   OUT=str(self.out))
        key = self.tmp / "home" / ".ssh" / "hermes_key"
        self.assertEqual(key.read_text(), self.KEY + "\n")  # literal \n, as some hosts store it, fixed
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.release()
        env = (self.out / "env.txt").read_text()
        self.assertNotIn("not-a-real-key", env)
        self.assertNotIn("HERMES_SSH_KEY=", env)
        self.assertIn("GIT_SSH_COMMAND=", env)  # so a publish step can push

    def test_a_missing_repository_stops_the_start(self):
        result = subprocess.run(["bash", str(STAGING)], capture_output=True, text=True, timeout=60,
                                env=cli_env({"HERMES_REPO": str(self.tmp / "nope.git"),
                                             "HERMES_STAGING_DIR": str(self.work),
                                             "HOME": str(self.tmp / "home")}))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("can't clone", result.stderr)

    test_a_full_release_pushes_the_tag_to_the_bare_origin = None


if __name__ == "__main__":
    unittest.main()
