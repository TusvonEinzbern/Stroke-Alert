"""Tier 4: Realistic end-to-end application workload & course grading scenarios."""

from __future__ import annotations

import contextlib
import inspect
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import unittest
import urllib.request
import zipfile
from unittest.mock import patch

import cv2
import numpy as np

from tests_e2e.fixtures import (
    build_fall_sequence,
    build_immobility_sequence,
    get_detectable_images,
    get_detectable_sample_clip,
    make_pose,
    write_synthetic_mp4,
)
from tests_e2e.inspectors import inspect_csv, inspect_mp4, inspect_pptx
from tests_e2e.isolation import ASD_ROOT, IsolatedRuntime


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestTier4E2EScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._iso = IsolatedRuntime()
        cls._iso.__enter__()
        from dashboard import create_app
        from stroke_risk_engine import StrokeRiskEngine

        cls.engine = StrokeRiskEngine()
        cls.app = create_app(cls.engine)
        cls.client = cls.app.test_client()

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
        config.DASHBOARD_PASSWORD = ""
        with contextlib.closing(sqlite3.connect(self._iso.db_path)) as conn:
            conn.execute("DELETE FROM events")
            conn.commit()
        for f in os.listdir(self._iso.records_dir):
            try:
                os.remove(os.path.join(self._iso.records_dir, f))
            except OSError:
                pass

    def test_scenario_1_fall_immobility_db_blackbox_dashboard_csv(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn("timestamp", sig.parameters, "Requires StrokeRiskEngine.process_frame(frame, timestamp=None)")
        import config

        config.NTFY_TOPIC = "hg_s1_topic"
        frame = np.full((480, 640, 3), 90, dtype=np.uint8)
        fall_seq = build_fall_sequence(start_ts=1000.0, on_floor_seconds=3.5)
        imm_seq = build_immobility_sequence(start_ts=fall_seq[-1].timestamp + 0.5, duration=11.0, step=0.5)
        seq = fall_seq + imm_seq
        idx = {"i": 0}

        def _next_pose(_frm, timestamp=None):
            p = seq[min(idx["i"], len(seq) - 1)]
            idx["i"] += 1
            return p

        with (
            patch.object(self.engine.pose_estimator, "process_frame", side_effect=_next_pose),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
            patch("requests.post") as mock_post,
        ):
            mock_post.return_value.status_code = 200
            for pd in seq:
                self.engine.process_frame(frame, timestamp=pd.timestamp)

        status = self.client.get("/api/status").get_json()
        self.assertEqual(status["current_risk_level"], "critical")
        self.assertGreaterEqual(status["total_alerts_sent"], 1)

        events_res = self.client.get("/api/events").get_json()
        self.assertGreaterEqual(len(events_res["history"]), 1)

        # Wait briefly for blackbox MP4
        deadline = time.time() + 3.0
        recs = []
        while time.time() < deadline:
            recs = self.client.get("/api/records").get_json()
            if recs:
                break
            time.sleep(0.05)
        self.assertGreaterEqual(len(recs), 1)

        csv_resp = self.client.get("/api/export_csv")
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = csv_resp.data.decode("utf-8-sig")
        self.assertIn("FALL", csv_text)

    def test_scenario_2_safe_zone_bed_suppression_vs_floor_fall(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn("timestamp", sig.parameters, "Requires StrokeRiskEngine.process_frame(frame, timestamp=None)")

        # Safe zone covers bed on left half (x: 0.05..0.45, y: 0.3..0.9)
        self.client.post(
            "/api/settings",
            json={"safe_zones": [{"x1": 0.05, "y1": 0.30, "x2": 0.45, "y2": 0.90, "label": "bed"}]},
        )
        frame = np.full((480, 640, 3), 70, dtype=np.uint8)

        # Person lying inside bed safe zone -> suppressed (normal)
        bed_seq = build_immobility_sequence(start_ts=2000.0, cx=0.25, cy=0.60, duration=12.0, step=0.5)
        idx = {"i": 0}
        with (
            patch.object(
                self.engine.pose_estimator,
                "process_frame",
                side_effect=lambda _f, timestamp=None: bed_seq[min(idx.update({"i": idx["i"] + 1}) or idx["i"] - 1, len(bed_seq) - 1)],
            ),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            for pd in bed_seq:
                res_bed = self.engine.process_frame(frame, timestamp=pd.timestamp)
        self.assertEqual(res_bed["risk_level"], "normal")

        # Person falls on floor on right half (cx=0.75) outside bed safe zone -> critical
        self.engine.reset()
        floor_seq = build_fall_sequence(start_ts=2100.0, cx=0.75, floor_y=0.80, on_floor_seconds=3.5)
        idx2 = {"i": 0}
        with (
            patch.object(
                self.engine.pose_estimator,
                "process_frame",
                side_effect=lambda _f, timestamp=None: floor_seq[min(idx2.update({"i": idx2["i"] + 1}) or idx2["i"] - 1, len(floor_seq) - 1)],
            ),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            for pd in floor_seq:
                res_floor = self.engine.process_frame(frame, timestamp=pd.timestamp)
        self.assertIn(res_floor["risk_level"], ("high", "critical"))

    def test_scenario_3_hands_up_cancel_and_dashboard_demo_lifecycle(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn("timestamp", sig.parameters, "Requires StrokeRiskEngine.process_frame(frame, timestamp=None)")
        frame = np.full((480, 640, 3), 65, dtype=np.uint8)

        self.client.post("/api/settings", json={"demo_mode": True})
        self.client.post("/api/demo_trigger", json={"event_type": "fall"})
        with (
            patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(3000.0, posture="lying")),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            self.engine.process_frame(frame, timestamp=3000.0)
        self.assertEqual(self.client.get("/api/status").get_json()["current_risk_level"], "critical")

        # Hands-up cancel gesture (>= 1.0s in demo mode)
        for dt in (0.5, 1.8):
            with (
                patch.object(
                    self.engine.pose_estimator,
                    "process_frame",
                    return_value=make_pose(3000.0 + dt, posture="upright", wrists_above_nose=True),
                ),
                patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
            ):
                self.engine.process_frame(frame, timestamp=3000.0 + dt)
        self.assertEqual(self.client.get("/api/status").get_json()["current_risk_level"], "normal")

        # Demo trigger immobility then API reset
        self.client.post("/api/demo_trigger", json={"event_type": "immobility"})
        with (
            patch.object(self.engine.pose_estimator, "process_frame", return_value=make_pose(3005.0, posture="lying")),
            patch.object(self.engine.pose_estimator, "draw_landmarks", side_effect=lambda frm, _pd: frm),
        ):
            self.engine.process_frame(frame, timestamp=3005.0)
        self.assertEqual(self.client.get("/api/status").get_json()["current_risk_level"], "critical")
        self.client.post("/api/demo_trigger", json={"event_type": "reset"})
        self.assertEqual(self.client.get("/api/status").get_json()["current_risk_level"], "normal")

    def test_scenario_4_headless_main_cli_live_http_and_clean_shutdown(self):
        port = _find_free_port()
        mp4_path = write_synthetic_mp4(os.path.join(self._iso.temp_dir, "cli_live.mp4"), num_frames=30, fps=15.0)
        cfg_path = os.path.join(self._iso.temp_dir, "cli_config.json")
        zones_path = os.path.join(self._iso.temp_dir, "cli_zones.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "DASHBOARD_HOST": "127.0.0.1",
                    "DASHBOARD_PORT": port,
                    "FURNITURE_DETECTION_ENABLED": False,
                    "NTFY_TOPIC": "",
                },
                f,
            )
        with open(zones_path, "w", encoding="utf-8") as f:
            json.dump([{"x1": 0.0, "y1": 0.0, "x2": 0.2, "y2": 0.2, "label": "desk"}], f)

        # Isolate DB/log/base paths in child before calling main.main()
        wrapper = (
            "import os, sys, sqlite3, config; "
            f"config.BASE_DIR = {self._iso.temp_dir!r}; "
            f"config.DATA_DIR = {self._iso.data_dir!r}; "
            f"config.SETTINGS_FILE = {self._iso.settings_file!r}; "
            f"config.USER_SETTINGS_FILE = {self._iso.user_settings_file!r}; "
            f"config.SAFE_ZONES_FILE = {self._iso.safe_zones_file!r}; "
            f"config.LOG_FILE = {self._iso.log_file!r}; "
            "prod_db = os.path.normcase(os.path.abspath(os.path.join(r'" + ASD_ROOT + "', 'health_guard.db'))); "
            "orig_conn = sqlite3.connect; "
            f"tmp_db = {self._iso.db_path!r}; "
            "sqlite3.connect = lambda p, *a, **k: orig_conn(tmp_db if os.path.normcase(os.path.abspath(str(p)))==prod_db else p, *a, **k); "
            "import database; database.DB_PATH = tmp_db; sqlite3.connect = orig_conn; database.init_db(); "
            "import main; "
            f"sys.argv = ['main.py', '--source', {mp4_path!r}, '--dashboard', '--no-display', '--config', {cfg_path!r}, '--safe-zones', {zones_path!r}]; "
            "main.main()"
        )
        env = dict(os.environ)
        env["HEALTHGUARD_DB_PATH"] = self._iso.db_path
        env["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
        proc = subprocess.Popen(
            [sys.executable, "-c", wrapper],
            cwd=ASD_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            status_data = None
            deadline = time.time() + 15.0
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.0) as resp:
                        if resp.status == 200:
                            body = json.loads(resp.read().decode("utf-8"))
                            if body.get("is_running") and body.get("camera_connected"):
                                status_data = body
                                break
                except Exception:
                    time.sleep(0.25)

            self.assertIsNotNone(status_data, f"Headless main.py dashboard did not become ready on port {port}")
            self.assertTrue(status_data["is_running"])
            self.assertTrue(status_data["camera_connected"])

            # Verify MJPEG /api/video_feed returns JPEG frame boundary
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/video_feed", timeout=3.0) as feed:
                chunk = feed.read(2048)
                self.assertIn(b"--frame", chunk)
                self.assertIn(b"image/jpeg", chunk)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_scenario_5_real_mediapipe_pipeline_on_detectable_footage(self):
        clip = get_detectable_sample_clip()
        self.assertTrue(os.path.isfile(clip), f"Missing detectable clip: {clip}")
        fall_img_path, imm_img_path = get_detectable_images()
        self.assertTrue(os.path.isfile(fall_img_path))
        self.assertTrue(os.path.isfile(imm_img_path))

        # Run real MediaPipe PoseEstimator + StrokeRiskEngine on real recorded frames
        cap = cv2.VideoCapture(clip)
        self.assertTrue(cap.isOpened())
        detected = 0
        lying_count = 0
        try:
            for _ in range(12):
                ok, frm = cap.read()
                if not ok or frm is None:
                    break
                res = self.engine.process_frame(frm)
                pd = res["pose_data"]
                if pd and pd.is_detected:
                    detected += 1
                    if pd.posture == "lying":
                        lying_count += 1
        finally:
            cap.release()

        self.assertGreaterEqual(detected, 8, f"Expected real MediaPipe detections on {clip}, got {detected}/12")
        self.assertGreaterEqual(lying_count, 5, f"Expected lying posture on {clip}, got {lying_count}")

        # Verify demo_end_to_end.mp4 (M3 deliverable) also passes real MediaPipe check
        demo_mp4 = os.path.join(ASD_ROOT, "report", "demo_end_to_end.mp4")
        self.assertTrue(os.path.isfile(demo_mp4), "Missing report/demo_end_to_end.mp4")
        demo_info = inspect_mp4(demo_mp4, sample_frames=10, run_pose=True, pose_estimator=self.engine.pose_estimator)
        self.assertGreaterEqual(demo_info["pose_detected"], 5)

    def test_scenario_6_full_course_grading_deliverable_audit_xref_and_neg(self):
        # E2E-XREF.1: Cross-artifact numerical consistency
        tex_path = os.path.join(ASD_ROOT, "bao_cao_san_pham.tex")
        pptx_path = os.path.join(ASD_ROOT, "report", "HealthGuard_AI_Defense.pptx")
        exp_csv_path = os.path.join(ASD_ROOT, "report", "experiment_results.csv")
        runner_path = os.path.join(ASD_ROOT, "scripts", "run_experiments.py")
        overleaf_zip = os.path.join(ASD_ROOT, "report", "Overleaf_Report_HealthGuard.zip")

        for p in (tex_path, pptx_path, exp_csv_path, runner_path, overleaf_zip):
            self.assertTrue(os.path.isfile(p), f"Missing course deliverable: {p}")

        with open(tex_path, "r", encoding="utf-8") as f:
            tex = f.read()
        pptx_info = inspect_pptx(pptx_path)
        csv_info = inspect_csv(exp_csv_path)

        import config

        # Key parameter consistency between config.py and report
        self.assertIn(str(config.FALL_VELOCITY_THRESHOLD).replace(".", ","), tex.replace(".", ","))
        self.assertIn("MediaPipe", pptx_info["full_text"])
        self.assertIn("EfficientDet-Lite0", pptx_info["full_text"])
        self.assertNotIn("sim_fall.mp4", tex)
        self.assertNotIn("sim_fall.mp4", pptx_info["full_text"])
        self.assertGreaterEqual(len(csv_info["rows"]), 15)

        # E2E-NEG.1 (a): run_experiments.py fails cleanly on nonexistent --video input
        neg = subprocess.run(
            [sys.executable, runner_path, "--video", "nonexistent_missing_video_12345.mp4"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertNotEqual(neg.returncode, 0, "run_experiments.py must exit non-zero for nonexistent --video")

        # E2E-NEG.1 (b): Overleaf_Report_HealthGuard.zip excludes stale patch*.py, DB, logs
        with zipfile.ZipFile(overleaf_zip, "r") as zf:
            names = zf.namelist()
            bad = [
                n for n in names
                if os.path.basename(n).startswith("patch")
                or n.endswith(".db")
                or n.endswith(".log")
            ]
            self.assertEqual(bad, [], f"Overleaf zip ships forbidden files: {bad}")
