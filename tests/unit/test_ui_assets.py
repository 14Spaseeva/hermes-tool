"""Unit: which built files `hermes ui` serves without the token (ADR 0011).

Runs against a temporary folder, so it can hold file types a real build doesn't have.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hermes.ui import server


class Assets(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        assets = root / "static" / "assets"
        assets.mkdir(parents=True)
        for name in ("app.js", "app.css", "logo.svg", "app.js.map", "font.woff2", "README"):
            (assets / name).write_text(name, encoding="utf-8")
        patcher = mock.patch.object(server.resources, "files", return_value=root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_js_and_css_are_served_with_their_type(self):
        self.assertEqual(server._asset("app.js"), (b"app.js", "text/javascript; charset=utf-8"))
        self.assertEqual(server._asset("app.css"), (b"app.css", "text/css; charset=utf-8"))

    def test_other_files_are_not_served_even_when_they_exist(self):
        for name in ("logo.svg", "app.js.map", "font.woff2", "README"):
            with self.subTest(name=name):
                self.assertIsNone(server._asset(name))

    def test_a_missing_file_is_not_served(self):
        self.assertIsNone(server._asset("missing.js"))


if __name__ == "__main__":
    unittest.main()
