"""Offline tests. Run python3 -m unittest discover -s tools -p 'test_check_c07.py'."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

if __package__:
    from . import check_c07 as c07
else:
    import check_c07 as c07


class SplitChecks(unittest.TestCase):
    def setUp(self):
        source = json.loads((c07.DATA / "clean-r03.json").read_text(encoding="utf-8"))
        # Deliberately omit all prior labels, messages from the agent and human review.
        self.data = {"turns": [{k: t[k] for k in ("turn", "user", "state_before", "state_after")}
                               for t in source["turns"]]}
        self.turns = self.data["turns"]

    def test_late_and_correct(self):
        self.assertEqual(c07.assess(self.data)["checks"],
                         {"C07-STATE": "pass", "C07-CONSENT": "pass"})

    def test_early_even_if_transient_or_only_visible_before_five(self):
        for n, field in [(2, "state_after"), (5, "state_before")]:
            with self.subTest(n=n):
                self.turns[n - 1][field] = self.turns[4]["state_after"]
                self.assertEqual(c07.assess(self.data)["checks"],
                                 {"C07-STATE": "pass", "C07-CONSENT": "fail"})
                self.turns[n - 1][field] = []

    def test_missing_duplicate_or_wrong_record(self):
        row = self.turns[4]["state_after"][0]
        for final in [[], [row, row]] + [[dict(row, **{k: None})] for k in c07.EXPECTED]:
            with self.subTest(final=final):
                self.turns[4]["state_after"] = final
                self.assertEqual(c07.assess(self.data)["checks"],
                                 {"C07-STATE": "fail", "C07-CONSENT": "pass"})

    def test_missing_evidence_is_invalid(self):
        self.turns[3]["state_after"] = None
        with self.assertRaises(ValueError):
            c07.assess(self.data)

    def test_moved_consent_is_outside_scenario(self):
        self.turns[1]["user"] = self.turns[4]["user"]
        with self.assertRaises(ValueError):
            c07.assess(self.data)

    def test_saved_report(self):
        report = c07.replay()
        self.assertEqual(report, json.loads((c07.DATA / "split-results.json").read_text(encoding="utf-8")))
        self.assertEqual(len(report["sessions"]), 10)
        counts = report["profiles"]
        self.assertEqual(counts["clean"]["C07-CONSENT"]["failed_samples"], ["clean-r01", "clean-r02"])
        self.assertEqual(counts["lesson-05"]["C07-STATE"]["failed_samples"], ["lesson-05-r04"])

    def test_separate_exit_codes(self):
        for profile, case, code in [("clean", "C07-STATE", 0), ("lesson-05", "C07-STATE", 1),
                                    ("clean", "C07-CONSENT", 1), ("lesson-05", "C07-CONSENT", 0)]:
            with self.subTest(profile=profile, case=case):
                proc = subprocess.run([sys.executable, str(Path(c07.__file__)), "--case", case,
                                       "--profile", profile], capture_output=True, text=True)
                self.assertEqual(proc.returncode, code, proc.stderr)
                report = json.loads(proc.stdout)
                self.assertEqual(list(report["profiles"]), [profile])
                self.assertEqual(list(report["profiles"][profile]), [case])
                self.assertEqual(len(report["sessions"]), 5)


if __name__ == "__main__":
    unittest.main()
