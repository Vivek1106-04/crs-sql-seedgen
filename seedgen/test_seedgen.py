import os
import random
import tempfile
import time
import unittest
from pathlib import Path

import seedgen


class ParseScripts(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(seedgen.parse_scripts('{"scripts": ["SELECT 1;", "SELECT 2;"]}'), ["SELECT 1;", "SELECT 2;"])

    def test_code_fence_is_stripped(self):
        self.assertEqual(seedgen.parse_scripts('```json\n{"scripts": ["SELECT 1;"]}\n```'), ["SELECT 1;"])

    def test_bad_replies_give_nothing(self):
        for reply in ("not json", "[]", '{"scripts": "SELECT 1;"}', '{"other": []}', ""):
            self.assertEqual(seedgen.parse_scripts(reply), [])

    def test_non_strings_and_blanks_are_dropped(self):
        self.assertEqual(seedgen.parse_scripts('{"scripts": ["SELECT 1;", 3, null, "  "]}'), ["SELECT 1;"])


class ParseMerge(unittest.TestCase):
    def test_reads_new_files_and_features(self):
        output = "INFO: ...\nMERGE-OUTER: 3 new files with 57 new features added; 12 new coverage edges\n"
        self.assertEqual(seedgen.parse_merge(output), (3, 57))

    def test_missing_summary_counts_as_nothing(self):
        self.assertEqual(seedgen.parse_merge("crashed before summary"), (0, 0))


class PickArea(unittest.TestCase):
    def test_productive_area_is_favoured(self):
        best = seedgen.FEATURE_AREAS[0]
        stats = {area: (10, 0) for area in seedgen.FEATURE_AREAS}
        stats[best] = (10, 1000)
        rng = random.Random(1)
        picks = [seedgen.pick_area(stats, rng) for _ in range(500)]
        self.assertGreater(picks.count(best), 300)

    def test_every_area_can_still_be_explored(self):
        stats = {seedgen.FEATURE_AREAS[0]: (10, 1000)}
        rng = random.Random(2)
        picks = {seedgen.pick_area(stats, rng) for _ in range(2000)}
        self.assertEqual(picks, set(seedgen.FEATURE_AREAS))


class Selector(unittest.TestCase):
    def test_prefix_is_byte_then_newline(self):
        rng = random.Random(0)
        outputs = [seedgen.with_selector("SELECT 1;", rng) for _ in range(50)]
        prefixed = [o for o in outputs if o != b"SELECT 1;"]
        self.assertTrue(prefixed)
        self.assertTrue(all(o[1:2] == b"\n" and o[2:] == b"SELECT 1;" for o in prefixed))

    def test_lone_surrogate_from_model_does_not_crash(self):
        script = seedgen.parse_scripts('{"scripts": ["SELECT \'\\ud800\';"]}')[0]
        output = seedgen.with_selector(script, random.Random(0))
        self.assertTrue(output.endswith(b"SELECT '\xed\xa0\x80';"))


class Merge(unittest.TestCase):
    def harness(self, tmp, body):
        path = Path(tmp) / "harness"
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return str(path)

    def test_reads_merge_line_despite_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness = self.harness(tmp, "printf '\\377\\n'\necho 'MERGE-OUTER: 3 new files with 7 new features added'\n")
            self.assertEqual(seedgen.merge(harness, tmp, tmp), (3, 7))

    def test_timeout_counts_as_no_gain_and_kills_children(self):
        original = seedgen.MERGE_TIMEOUT
        seedgen.MERGE_TIMEOUT = 1
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pid_file = Path(tmp) / "child.pid"
                harness = self.harness(tmp, f"sleep 60 &\necho $! > {pid_file}\nwait\n")
                started = time.time()
                self.assertEqual(seedgen.merge(harness, tmp, tmp), (0, 0))
                self.assertLess(time.time() - started, 10)
                child = int(pid_file.read_text())
                for _ in range(50):
                    try:
                        os.kill(child, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.1)
                else:
                    self.fail("inner merge process survived the timeout")
        finally:
            seedgen.MERGE_TIMEOUT = original


if __name__ == "__main__":
    unittest.main()
