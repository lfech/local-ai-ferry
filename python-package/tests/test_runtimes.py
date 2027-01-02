"""The runtimes file: step durations, transfer rates and test runtimes in one place, and the estimates from it."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from loaf import progress, runtimes, statusline
from loaf.progress import Progress, StageProgress


class RuntimesFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "runtimes.json"

    # Each sample updates the moving mean and keeps the last, shortest and longest one, the count and the time.
    def test_a_sample_keeps_mean_last_range_count_and_time(self):
        entry = runtimes.sample(None, 10.0, 0.3)
        entry = runtimes.sample(entry, 20.0, 0.3)
        self.assertEqual((entry["mean"], entry["last"], entry["min"], entry["max"], entry["runs"]), (13.0, 20.0, 10.0, 20.0, 2))
        self.assertRegex(entry["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        # A bare mean of an older file counts as one run.
        self.assertEqual(runtimes.sample({"mean": 10.0}, 10.0, 0.3)["runs"], 2)

    # A bare mean of an older launcher and a blend of one with samples, whose mean lies outside the samples' range, are
    # stale: the estimate of a blend is its last sample. A moving mean of samples is not stale.
    def test_a_stale_mean_is_found_and_estimated_by_its_last_sample(self):
        blended = {"mean": 2180.6, "min": 0.0008, "max": 0.0008, "last": 0.0008, "runs": 2}
        measured = runtimes.sample(runtimes.sample(None, 10.0, 0.25), 20.0, 0.25)
        self.assertTrue(runtimes.stale({"mean": 2907.0}))
        self.assertTrue(runtimes.stale(blended))
        self.assertFalse(runtimes.stale(measured))
        self.assertFalse(runtimes.stale({"mean": 1000, "runs": 3}))
        self.assertFalse(runtimes.stale(None))
        self.assertEqual(runtimes.estimate(blended), 0.0008)
        self.assertEqual(runtimes.estimate({"mean": 2907.0}), 2907.0)
        self.assertEqual(runtimes.estimate(measured), measured["mean"])

    # Unusable entries are dropped, bare numbers become entries, and a file that is not an object is refused.
    def test_load_keeps_valid_entries_only(self):
        self.path.write_text(json.dumps({
            "steps": {"setup": {"Build": 3, "Bad": -1, "Text": "x"}, "broken": []},
            "transfers": {"hash": {"rate": 100.0, "runs": 2}, "nan": {"rate": "fast"}},
            "tests": {"a": None, "b": 2.5, "c": {"mean": 1, "runs": 0}, "d": "x"},
        }), encoding="utf-8")
        loaded = runtimes.load(self.path)
        self.assertEqual(loaded["steps"], {"setup": {"Build": {"mean": 3.0}}, "broken": {}})
        self.assertEqual(loaded["transfers"], {"hash": {"rate": 100.0, "runs": 2}})
        self.assertEqual(loaded["tests"], {"a": None, "b": {"mean": 2.5}, "c": {"mean": 1.0}})
        self.path.write_text("[1]", encoding="utf-8")
        with self.assertRaises(ValueError):
            runtimes.load(self.path)
        self.assertEqual(runtimes.load_or_empty(self.path), {"steps": {}, "transfers": {}, "tests": {}})

    # An update keeps the other sections; a missing data folder is not created and only loses the sample.
    def test_updates_keep_other_sections_and_need_the_folder(self):
        runtimes.update(self.path, lambda document: document["tests"].update(a=None))
        runtimes.update(self.path, lambda document: document["transfers"].update(hash={"rate": 5.0}))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),
                         {"steps": {}, "tests": {"a": None}, "transfers": {"hash": {"rate": 5.0}}})
        missing = self.root / "missing/runtimes.json"
        self.assertFalse(runtimes.try_update(missing, lambda document: None))
        self.assertFalse(missing.parent.exists())


class StepRuntimeTests(unittest.TestCase):
    # A step takes over the durations of the older per-log file, writes its runtime to the log and records details.
    def test_steps_move_older_timings_and_log_their_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log, path = root / "logs/setup.log", root / "runtimes.json"
            log.parent.mkdir()
            legacy = log.with_suffix(statusline.TIMINGS_SUFFIX)
            legacy.write_text(json.dumps({"Build it": 20.0, "Pull it": 30.0}), encoding="utf-8")

            steps = statusline.Steps(log, runtimes_path=path)
            self.assertEqual(steps.timings, {"Build it": 20.0, "Pull it": 30.0})
            with redirect_stdout(StringIO()), steps:
                self.assertEqual(steps.run("Build it", lambda: None), "ok")

            self.assertFalse(legacy.exists())
            stored = json.loads(path.read_text(encoding="utf-8"))["steps"]["setup"]
            self.assertEqual(stored["Pull it"], {"mean": 30.0})
            self.assertEqual(stored["Build it"]["runs"], 2)
            self.assertLess(stored["Build it"]["mean"], 20.0)
            self.assertRegex(log.read_text(encoding="utf-8"), r"== Build it\n-- ok after \d+\.\d s \(estimate 20\.0 s\)\n")

            with redirect_stdout(StringIO()), statusline.Steps(log, runtimes_path=path) as steps:
                steps.run("Build it", lambda: None)
            self.assertRegex(log.read_text(encoding="utf-8"),
                             r"-- ok after \d+\.\d s \(estimate \d+\.\d s from 2 runs, \d+\.\d-\d+\.\d s\)\n")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["steps"]["setup"]["Build it"]["runs"], 3)


class TransferRuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "runtimes.json"

    # Before its own rate settles, a transfer is estimated with the stored rate of its kind; it then records its rate.
    def test_a_transfer_uses_and_records_the_rate_of_its_kind(self):
        self.path.write_text(json.dumps({"transfers": {"hash": {"rate": 1000.0, "runs": 1}}}), encoding="utf-8")
        output = StringIO()
        # The samples are written when the recording ends, still with the small limits of this test.
        with redirect_stderr(output), patch.object(runtimes, "MIN_TRANSFER_BYTES", 1), \
                patch.object(runtimes, "MIN_TRANSFER_SECONDS", 0), runtimes.recording(self.path):
            with Progress("  Hash x", 5000, kind="hash") as meter:
                meter.render(meter.started + 1)
                meter.advance(5000)
            self.assertIn("ETA ~5s", output.getvalue())
            # Another kind has no estimate yet.
            self.assertIsNone(runtimes.rate("unpack"))

        entry = json.loads(self.path.read_text(encoding="utf-8"))["transfers"]["hash"]
        self.assertEqual((entry["runs"], entry["bytes"]), (2, 5000))
        self.assertGreater(entry["last_rate"], 0)

    # Without a runtimes file, a transfer neither estimates from history nor records.
    def test_without_a_file_nothing_is_estimated_or_recorded(self):
        with redirect_stderr(StringIO()) as output, runtimes.recording(None):
            with Progress("  Hash x", 5000, kind="hash") as meter:
                meter.render(meter.started + 1)
        self.assertNotIn("ETA", output.getvalue())
        self.assertFalse(self.path.exists())

    # Each backup stage is estimated with the rate of its kind; the probe is only needed while a kind has none.
    def test_stages_use_the_rate_of_their_kind(self):
        self.path.write_text(json.dumps({"transfers": {"archive": {"rate": 100.0}, "compress": {"rate": 1000.0}}}),
                             encoding="utf-8")
        stages = [("Collect project files", 1000, "archive"), ("Write export archive", 2000, "compress")]
        lines = []
        with runtimes.recording(self.path):
            self.assertIsNotNone(progress.stage_rates(stages))
            self.assertIsNone(progress.stage_rates([*stages, ("Save Docker images", 1, "docker-save")]))
            StageProgress(stages, 0.0, lines.append, interval=0).start(0)
        self.assertEqual(lines, ["0% · Stage 1/2 Collect project files: 0% (0 B / 1000 B) · Total ETA 12 s"])


if __name__ == "__main__":
    unittest.main()
