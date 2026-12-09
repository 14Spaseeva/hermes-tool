"""Unit: run records on disk (S7a, ADR 0009). A temporary folder, no git."""

import tempfile
import unittest
from pathlib import Path

from hermes.pipeline import Attempt, FileRecords
from hermes.pipeline.records import PassedStep


class FileRecordsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "hermes" / "runs"
        self.records = FileRecords(self.dir)

    def tearDown(self):
        self._tmp.cleanup()

    def failed(self, attempt_id, base="c1", left="c2", component="core"):
        attempt = Attempt(id=attempt_id, component=component, base=base, tag="core/v2.0.0",
                          status="failed")
        attempt.passed["a"] = PassedStep("f1", base, base, {"k": "v"})
        attempt.passed["b"] = PassedStep("f2", base, left)
        self.records.save(attempt)
        return attempt

    def test_round_trip_keeps_the_passing_order_and_outputs(self):
        self.failed("20261207T100000Z-aaaa")
        found = self.records.unfinished("core", "c2")
        self.assertEqual(list(found.passed), ["a", "b"])
        self.assertEqual(found.passed["a"].outputs, {"k": "v"})
        self.assertEqual(found.left, "c2")

    def test_found_from_the_base_or_the_left_commit_only(self):
        self.failed("20261207T100000Z-aaaa")
        self.assertIsNotNone(self.records.unfinished("core", "c1"))
        self.assertIsNone(self.records.unfinished("core", "c9"))
        self.assertIsNone(self.records.unfinished("cli", "c1"))

    def test_newest_unfinished_attempt_wins(self):
        self.failed("20261207T100000Z-aaaa")
        self.failed("20261207T110000Z-bbbb")
        self.assertEqual(self.records.unfinished("core", "c1").id, "20261207T110000Z-bbbb")

    def test_finished_attempts_are_not_continued(self):
        attempt = self.failed("20261207T100000Z-aaaa")
        attempt.status = "passed"
        self.records.save(attempt)
        self.assertIsNone(self.records.unfinished("core", "c1"))

    def test_a_damaged_record_is_skipped(self):
        self.failed("20261207T100000Z-aaaa")
        (self.dir / "20261207T120000Z-zzzz.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.records.unfinished("core", "c1").id, "20261207T100000Z-aaaa")

    def test_records_that_arent_attempts_are_skipped(self):
        self.failed("20261207T100000Z-aaaa")
        for name, text in (("20261207T120000Z-list", "[]"), ("20261207T120001Z-num", "3"),
                           ("20261207T120002Z-keys", '{"id": "x"}')):
            (self.dir / f"{name}.json").write_text(text, encoding="utf-8")
        self.assertEqual(self.records.unfinished("core", "c1").id, "20261207T100000Z-aaaa")

    def test_only_the_newest_attempt_for_that_commit_counts(self):
        self.failed("20261207T100000Z-aaaa")
        newer = self.failed("20261207T110000Z-bbbb")
        newer.status = "passed"
        self.records.save(newer)
        self.assertIsNone(self.records.unfinished("core", "c1"))

    def test_a_running_attempt_was_interrupted_and_can_be_continued(self):
        attempt = self.failed("20261207T100000Z-aaaa")
        attempt.status = "running"
        self.records.save(attempt)
        self.assertIsNotNone(self.records.unfinished("core", "c1"))

    def test_no_folder_yet_means_no_attempt(self):
        self.assertIsNone(self.records.unfinished("core", "c1"))


if __name__ == "__main__":
    unittest.main()
