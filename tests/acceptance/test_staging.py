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

from tests.support.gitenv import REPO_ROOT, cli_env

STAGING = REPO_ROOT / "scripts" / "staging.sh"


@unittest.skipIf(os.name == "nt", "staging runs in a Linux container")
class Staging(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.work = tmp / "staging"
        # `hermes` on PATH, as in the image: this checkout's package under the test Python.
        shim = tmp / "bin"
        shim.mkdir()
        (shim / "hermes").write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m hermes "$@"\n')
        (shim / "hermes").chmod(0o755)
        env = cli_env({"PORT": "0", "HERMES_STAGING_DIR": str(self.work),
                       "HERMES_UI_TOKEN": "staging-token-0123456789"})
        env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
        self.server = subprocess.Popen(["bash", str(STAGING)], env=env, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)
        url = self.server.stdout.readline().strip()
        if not url.startswith("http://0.0.0.0:"):
            self.server.terminate()
            self.fail(f"no URL on stdout: {url!r}; stderr: {self.server.communicate(timeout=10)[1]}")
        self.base = "http://127.0.0.1:" + url.split(":")[2].split("/")[0]

    def tearDown(self):
        self.server.terminate()
        self.server.communicate(timeout=10)
        self._tmp.cleanup()

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            self.base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"X-Hermes-Token": "staging-token-0123456789", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())

    def origin_tags(self):
        return subprocess.run(["git", "-C", str(self.work / "origin.git"), "tag", "--list", "core/*"],
                              capture_output=True, text=True, check=True).stdout.split()

    def test_a_full_release_pushes_the_tag_to_the_bare_origin(self):
        with urllib.request.urlopen(self.base + "/healthz", timeout=10) as response:
            self.assertEqual(response.read(), b"ok\n")
        preview = self.call("POST", "/api/preview", {"component": "core"})
        self.assertEqual(preview["point_of_no_return"], "push-tag")
        self.assertNotIn("core/v2.0.0", self.origin_tags())
        run = self.call("POST", "/api/runs", {"component": "core"})
        with urllib.request.urlopen(f"{self.base}/api/runs/{run['id']}/events?token=staging-token-0123456789",
                                    timeout=60) as stream:
            lines = [line.decode() for line in stream]
        done = json.loads(lines[-2][len("data: "):])
        self.assertEqual(done["outcome"], "created", done)
        self.assertEqual({s["name"]: s["status"] for s in done["steps"]}["announce"], "passed")
        self.assertIn("core/v2.0.0", self.origin_tags())


if __name__ == "__main__":
    unittest.main()
