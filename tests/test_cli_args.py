"""CLI argument-validation tests.

Every case exits via ``parser.error``/``--help`` before any simulator or
model path runs, so these stay headless, offline, and fast.
"""
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from roboarm import cli


class CliArgumentTests(unittest.TestCase):
    def assert_main_exits(self, argv, code):
        stderr = io.StringIO()
        with patch("sys.argv", ["roboarm.cli", *argv]):
            with redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as caught:
                    cli.main()
        self.assertEqual(caught.exception.code, code)
        return stderr.getvalue()

    def test_help_exits_zero_without_starting_a_run(self):
        stdout = io.StringIO()
        with patch("sys.argv", ["roboarm.cli", "--help"]):
            with redirect_stdout(stdout):
                with self.assertRaises(SystemExit) as caught:
                    cli.main()
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("--evaluate-catalog", stdout.getvalue())

    def test_max_turns_must_be_positive(self):
        message = self.assert_main_exits(["--max-turns", "0"], 2)
        self.assertIn("max-turns must be positive", message)

    def test_variation_cm_must_be_within_bounds(self):
        for value in ("-1", "6.5"):
            with self.subTest(value=value):
                message = self.assert_main_exits(["--variation-cm", value], 2)
                self.assertIn("variation-cm must be between 0 and 6", message)

    def test_max_tasks_must_be_positive(self):
        message = self.assert_main_exits(["--max-tasks", "0"], 2)
        self.assertIn("max-tasks must be positive", message)

    def test_evaluate_catalog_rejects_model_flag(self):
        message = self.assert_main_exits(["--evaluate-catalog", "--model"], 2)
        self.assertIn("--evaluate-catalog is offline; omit --model", message)

    def test_unknown_scenario_is_rejected_by_argparse(self):
        self.assert_main_exits(["--scenario", "not-a-scenario"], 2)


if __name__ == "__main__":
    unittest.main()
