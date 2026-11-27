"""
Unit and integration tests for scripts/run_experiments.py and Milestone M3 deliverables:
- d:\\ASD\\scripts\\run_experiments.py
- d:\\ASD\\report\\Bang_kiem_tra_test_thu_HealthGuard.xlsx
- d:\\ASD\\report\\experiment_results.csv
- d:\\ASD\\report\\demo_end_to_end.mp4
"""

import csv
import os
import subprocess
import sys
import tempfile
import unittest

ASD_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ASD_ROOT not in sys.path:
    sys.path.insert(0, ASD_ROOT)

from tests_e2e.inspectors import inspect_mp4, inspect_xlsx


class TestReproducibleExperiments(unittest.TestCase):
    def setUp(self) -> None:
        self.script_path = os.path.join(ASD_ROOT, "scripts", "run_experiments.py")
        self.xlsx_path = os.path.join(ASD_ROOT, "report", "Bang_kiem_tra_test_thu_HealthGuard.xlsx")
        self.csv_path = os.path.join(ASD_ROOT, "report", "experiment_results.csv")
        self.demo_video_path = os.path.join(ASD_ROOT, "report", "demo_end_to_end.mp4")

    def test_script_help_and_invalid_video_exit_code(self) -> None:
        proc_help = subprocess.run(
            [sys.executable, self.script_path, "--help"],
            cwd=ASD_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc_help.returncode, 0)
        self.assertIn("--output-dir", proc_help.stdout)

        proc_bad = subprocess.run(
            [sys.executable, self.script_path, "--video", os.path.join(ASD_ROOT, "nonexistent_video_999.mp4")],
            cwd=ASD_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(proc_bad.returncode, 0)

    def test_deterministic_output_in_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hg_test_exp_") as tmp1, tempfile.TemporaryDirectory(
            prefix="hg_test_exp_"
        ) as tmp2:
            for out_dir in (tmp1, tmp2):
                proc = subprocess.run(
                    [sys.executable, self.script_path, "--output-dir", out_dir],
                    cwd=ASD_ROOT,
                    capture_output=True,
                    text=True,
                    timeout=45,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

            with open(os.path.join(tmp1, "experiment_results.csv"), "r", encoding="utf-8-sig") as f1, open(
                os.path.join(tmp2, "experiment_results.csv"), "r", encoding="utf-8-sig"
            ) as f2:
                self.assertEqual(f1.read(), f2.read())

            xlsx_info = inspect_xlsx(os.path.join(tmp1, "Bang_kiem_tra_test_thu_HealthGuard.xlsx"))
            self.assertGreaterEqual(len(xlsx_info["sheets"]), 1)

    def test_production_experiment_artifacts_and_demo_video(self) -> None:
        self.assertTrue(os.path.isfile(self.xlsx_path))
        self.assertTrue(os.path.isfile(self.csv_path))
        self.assertTrue(os.path.isfile(self.demo_video_path))

        with open(self.csv_path, "r", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertGreaterEqual(len(rows), 25)

        vid_info = inspect_mp4(self.demo_video_path, sample_frames=5)
        self.assertTrue(vid_info["is_opened"])
        self.assertGreaterEqual(vid_info["frame_count"], 60)
        self.assertGreaterEqual(vid_info["duration"], 3.0)


if __name__ == "__main__":
    unittest.main()
