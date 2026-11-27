"""Tier 3: Pairwise cross-feature interactions, reproducible runner, video & PDF checks."""

from __future__ import annotations

import contextlib
import inspect
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from tests_e2e.fixtures import (
    build_fall_sequence,
    build_immobility_sequence,
    get_detectable_images,
    get_detectable_sample_clip,
    make_pose,
)
from tests_e2e.inspectors import (
    conditional_pdflatex_compile,
    inspect_csv,
    inspect_mp4,
    inspect_pdf,
    inspect_xlsx,
)
from tests_e2e.isolation import ASD_ROOT, IsolatedRuntime


class TestTier3Pairwise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._iso = IsolatedRuntime()
        cls._iso.__enter__()
        from stroke_risk_engine import StrokeRiskEngine

        cls.engine = StrokeRiskEngine()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.engine.shutdown()
        finally:
            cls._iso.__exit__(None, None, None)

    def setUp(self):
        import config

        self.engine.reset()
        self.engine.environment_analyzer.set_safe_zones([])
        config.set_demo_mode(False)
        config.PRIVACY_MODE = False
        config.NTFY_TOPIC = ""
        # Clear isolated DB rows between pairwise tests
        import sqlite3

        with contextlib.closing(sqlite3.connect(self._iso.db_path)) as conn:
            conn.execute("DELETE FROM events")
            conn.commit()
        for f in os.listdir(self._iso.records_dir):
            try:
                os.remove(os.path.join(self._iso.records_dir, f))
            except OSError:
                pass

    def test_pairwise_fall_plus_immobility_post_fall_escalation_db_and_blackbox(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn(
            "timestamp",
            sig.parameters,
            "PROJECT.md contract requires StrokeRiskEngine.process_frame(frame, timestamp=None)",
        )
        import config
        import database

        config.NTFY_TOPIC = "hg_pairwise_blackbox"
        frame = np.full((480, 640, 3), 80, dtype=np.uint8)
        fall_seq = build_fall_sequence(start_ts=1000.0, on_floor_seconds=3.5)
        imm_seq = build_immobility_sequence(start_ts=fall_seq[-1].timestamp + 0.5, duration=11.0, step=0.5)
        all_seq = fall_seq + imm_seq
        idx = {"i": 0}

        def _next_pose(_frm, timestamp=None):
            p = all_seq[min(idx["i"], len(all_seq) - 1)]
            idx["i"] += 1
            return p

        with (
            patch.object(self.engine.pose_estimator, "process_frame", side_effect=_next_pose),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
            patch("requests.post") as mock_post,
        ):
            mock_post.return_value.status_code = 200
            results = [self.engine.process_frame(frame, timestamp=pd.timestamp) for pd in all_seq]

        self.assertEqual(results[-1]["risk_level"], "critical")
        self.assertTrue(any(r["alert_sent"] for r in results))
        rows = database.get_recent_events(limit=20)
        self.assertGreaterEqual(len(rows), 1)
        self.assertTrue(any("Nguy cơ Đột Quỵ Cao" in r["description"] or r["event_type"] == "fall" for r in rows))

        # Wait briefly for blackbox daemon thread to flush MP4
        deadline = time.time() + 3.0
        mp4s = []
        while time.time() < deadline:
            mp4s = [f for f in os.listdir(self._iso.records_dir) if f.endswith(".mp4")]
            if mp4s and os.path.getsize(os.path.join(self._iso.records_dir, mp4s[0])) > 1024:
                break
            time.sleep(0.05)

        self.assertGreaterEqual(len(mp4s), 1, "Expected blackbox MP4 written to isolated records dir")
        bb_path = os.path.join(self._iso.records_dir, mp4s[0])
        bb_info = inspect_mp4(bb_path, sample_frames=3)
        self.assertTrue(bb_info["is_opened"])
        self.assertGreaterEqual(bb_info["frame_count"], 1)

    def test_pairwise_safe_zone_suppresses_in_prod_but_demo_mode_overrides(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn("timestamp", sig.parameters, "Requires process_frame(frame, timestamp=None)")
        import config

        self.engine.environment_analyzer.set_safe_zones([{"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0, "label": "bed"}])
        frame = np.full((480, 640, 3), 60, dtype=np.uint8)
        imm_seq = build_immobility_sequence(start_ts=3000.0, duration=16.0, step=0.5)
        idx = {"i": 0}

        def _next_pose(_frm, timestamp=None):
            p = imm_seq[min(idx["i"], len(imm_seq) - 1)]
            idx["i"] += 1
            return p

        with (
            patch.object(self.engine.pose_estimator, "process_frame", side_effect=_next_pose),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            for pd in imm_seq:
                res = self.engine.process_frame(frame, timestamp=pd.timestamp)
            self.assertEqual(res["risk_level"], "normal", "Safe zone must suppress lying immobility in prod mode")

        # Now enable DEMO_MODE + trigger demo event -> fires even with safe zone configured
        config.set_demo_mode(True)
        self.engine.trigger_demo_event("fall")
        with (
            patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(3100.0, posture="lying")),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            res_demo = self.engine.process_frame(frame, timestamp=3100.0)
        self.assertEqual(res_demo["risk_level"], "critical")

    def test_pairwise_cancel_gesture_vs_critical_upright_recovery(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn("timestamp", sig.parameters, "Requires process_frame(frame, timestamp=None)")
        frame = np.full((480, 640, 3), 50, dtype=np.uint8)

        # Trigger critical risk via demo_trigger
        self.engine.trigger_demo_event("fall")
        with (
            patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(4000.0, posture="lying")),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            r0 = self.engine.process_frame(frame, timestamp=4000.0)
        self.assertEqual(r0["risk_level"], "critical")

        # Upright recovery ALONE must NOT cancel critical risk
        for dt in (1.0, 2.0, 3.5, 4.5):
            with (
                patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(4000.0 + dt, posture="upright")),
                patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
            ):
                r_up = self.engine.process_frame(frame, timestamp=4000.0 + dt)
            self.assertEqual(r_up["risk_level"], "critical")

        # Hands-up cancel gesture held >= CANCEL_GESTURE_SECONDS (2.0s) MUST cancel critical risk
        for dt in (5.0, 6.0, 7.5):
            with (
                patch.object(
                    self.engine.pose_estimator,
                    "process_frame",
                    return_value=make_pose(4000.0 + dt, posture="upright", wrists_above_nose=True),
                ),
                patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
            ):
                r_hu = self.engine.process_frame(frame, timestamp=4000.0 + dt)
        self.assertEqual(r_hu["risk_level"], "normal")

    def test_pairwise_privacy_mode_masks_annotated_frame_and_blackbox_buffer(self):
        import config

        config.PRIVACY_MODE = True
        bright_frame = np.full((480, 640, 3), 200, dtype=np.uint8)
        self.engine.trigger_demo_event("fall")
        with (
            patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(5000.0, posture="lying")),
        ):
            res = self.engine.process_frame(bright_frame, timestamp=5000.0)
        out = res["annotated_frame"]
        # Bottom-right corner outside HUD overlay and skeleton should be pure black (0)
        self.assertEqual(int(out[400:460, 500:620].max()), 0)
        # Also verify latest_frame exposed for /api/video_feed is privacy-masked
        if getattr(self.engine, "latest_frame", None) is not None:
            self.assertEqual(int(self.engine.latest_frame[400:460, 500:620].max()), 0)

    def test_pairwise_settings_api_updates_engine_and_persists(self):
        from dashboard import create_app
        import config

        client = create_app(self.engine).test_client()
        resp = client.post(
            "/api/settings",
            json={
                "immobility_timeout": 20.0,
                "safe_zones": [{"x1": 0.2, "y1": 0.3, "x2": 0.7, "y2": 0.9, "label": "sofa"}],
                "privacy_mode": True,
                "demo_mode": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(self.engine.environment_analyzer.safe_zones), 1)
        self.assertTrue(config.PRIVACY_MODE)
        self.assertTrue(config.DEMO_MODE)

        # Reload into fresh state check
        self.assertTrue(
            os.path.isfile(self._iso.settings_file),
            "POST /api/settings did not persist to redirected config.SETTINGS_FILE",
        )
        config.set_demo_mode(False)
        config.PRIVACY_MODE = False
        reloaded = config.load_settings(path=self._iso.settings_file)
        self.assertTrue(reloaded["privacy_mode"])
        self.assertTrue(reloaded["demo_mode"])
        self.assertEqual(reloaded["immobility_timeout"], 20.0)

    def test_pairwise_e2e_run_1_and_2_reproducible_experiment_runner(self):
        runner = os.path.join(ASD_ROOT, "scripts", "run_experiments.py")
        self.assertTrue(os.path.isfile(runner), "Missing scripts/run_experiments.py")

        help_proc = subprocess.run([sys.executable, runner, "--help"], capture_output=True, text=True, timeout=15)
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)

        with tempfile.TemporaryDirectory(prefix="hg_exp_run1_") as d1, tempfile.TemporaryDirectory(prefix="hg_exp_run2_") as d2:
            p1 = subprocess.run([sys.executable, runner, "--output-dir", d1], capture_output=True, text=True, timeout=120)
            self.assertEqual(p1.returncode, 0, p1.stderr)
            p2 = subprocess.run([sys.executable, runner, "--output-dir", d2], capture_output=True, text=True, timeout=120)
            self.assertEqual(p2.returncode, 0, p2.stderr)

            csv1_candidates = [os.path.join(d1, f) for f in os.listdir(d1) if f.endswith(".csv")]
            xlsx1_candidates = [os.path.join(d1, f) for f in os.listdir(d1) if f.endswith(".xlsx")]
            csv2_candidates = [os.path.join(d2, f) for f in os.listdir(d2) if f.endswith(".csv")]
            self.assertGreaterEqual(len(csv1_candidates), 1, "run_experiments.py produced no .csv")
            self.assertGreaterEqual(len(xlsx1_candidates), 1, "run_experiments.py produced no .xlsx")

            c1 = inspect_csv(csv1_candidates[0])
            c2 = inspect_csv(csv2_candidates[0])
            x1 = inspect_xlsx(xlsx1_candidates[0])
            self.assertGreaterEqual(len(c1["rows"]), 15)
            self.assertGreaterEqual(len(x1["sheet_names"]), 1)
            self.assertEqual(c1["header"], c2["header"])
            self.assertEqual(len(c1["rows"]), len(c2["rows"]))

            # Compare against checked-in report/experiment_results.csv (E2E-RUN.2)
            checked_csv = os.path.join(ASD_ROOT, "report", "experiment_results.csv")
            self.assertTrue(os.path.isfile(checked_csv), "Missing report/experiment_results.csv")
            checked = inspect_csv(checked_csv)
            self.assertEqual(checked["header"], c1["header"])

    def test_pairwise_e2e_vid_1_and_2_demo_and_test_clips(self):
        demo_mp4 = os.path.join(ASD_ROOT, "report", "demo_end_to_end.mp4")
        self.assertTrue(os.path.isfile(demo_mp4), "Missing report/demo_end_to_end.mp4")
        demo_info = inspect_mp4(demo_mp4, sample_frames=12, run_pose=True, pose_estimator=self.engine.pose_estimator)
        self.assertTrue(demo_info["is_opened"])
        self.assertGreater(demo_info["min_std"], 5.0, "Blank/solid frame detected in demo_end_to_end.mp4")
        self.assertGreaterEqual(demo_info["moving_pairs"], max(1, demo_info["total_pairs"] // 2))
        self.assertGreaterEqual(
            demo_info["pose_detected"],
            6,
            f"Expected >=50% pose detection in demo_end_to_end.mp4, got {demo_info['pose_detected']}/12",
        )

        # Also verify detectable clip exists & yields >=50% valid PoseData (E2E-VID.2)
        clip = get_detectable_sample_clip()
        self.assertTrue(os.path.isfile(clip), f"Missing detectable sample clip: {clip}")
        clip_info = inspect_mp4(clip, sample_frames=8, run_pose=True, pose_estimator=self.engine.pose_estimator)
        self.assertGreaterEqual(clip_info["frame_count"], 60)
        self.assertGreaterEqual(clip_info["pose_detected"], 4)

    def test_pairwise_e2e_pdf_1_and_unit_suite_integration(self):
        tex_path = os.path.join(ASD_ROOT, "bao_cao_san_pham.tex")
        pdf_path = os.path.join(ASD_ROOT, "report", "bao_cao_san_pham.pdf")
        self.assertTrue(os.path.isfile(pdf_path), "Missing report/bao_cao_san_pham.pdf")

        compile_res = conditional_pdflatex_compile(tex_path, os.path.join(ASD_ROOT, "report"))
        if compile_res is not None:
            self.assertEqual(compile_res["returncode"], 0, compile_res["stdout"][-1000:])
            self.assertNotIn("Undefined references", compile_res["stdout"])

        pdf_info = inspect_pdf(pdf_path)
        self.assertTrue("HealthGuard" in pdf_info["extracted_text"], "Missing 'HealthGuard' in PDF text")
        self.assertFalse("2023xxxx" in pdf_info["extracted_text"], "Placeholder '2023xxxx' found in PDF text")
        self.assertGreaterEqual(os.path.getmtime(pdf_path), os.path.getmtime(tex_path) - 2.0)

        # Verify unit test suite tests/ exists & passes
        tests_dir = os.path.join(ASD_ROOT, "tests")
        self.assertTrue(os.path.isdir(tests_dir), "Missing d:\\ASD\\tests\\ unit test directory")
        env = dict(os.environ)
        env["HEALTHGUARD_DB_PATH"] = os.path.join(self._iso.temp_dir, "unit_suite.db")
        env["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", tests_dir],
            cwd=ASD_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
