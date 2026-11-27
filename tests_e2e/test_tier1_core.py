"""Tier 1: Isolated core happy-path tests across Product Areas A/B/C & Deliverables Area D."""

from __future__ import annotations

import inspect
import json
import os
import re
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import zipfile

import cv2

from tests_e2e.fixtures import (
    build_fall_sequence,
    build_immobility_sequence,
    get_detectable_images,
    make_pose,
    write_synthetic_mp4,
)
from tests_e2e.inspectors import (
    inspect_csv,
    inspect_mp4,
    inspect_pdf,
    inspect_pptx,
    inspect_xlsx,
    sha256_file,
)
from tests_e2e.isolation import ASD_ROOT, IsolatedRuntime


class TestTier1AreaAIngestionPoseDetectors(unittest.TestCase):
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
        self.engine.reset()

    def test_pose_estimator_timestamp_contract_and_real_detection(self):
        sig = inspect.signature(self.engine.pose_estimator.process_frame)
        self.assertIn(
            "timestamp",
            sig.parameters,
            "PROJECT.md contract requires PoseEstimator.process_frame(frame, timestamp=None)",
        )
        fall_img_path, _ = get_detectable_images()
        self.assertTrue(os.path.isfile(fall_img_path), f"Missing sample image: {fall_img_path}")
        frame = cv2.imread(fall_img_path)
        self.assertIsNotNone(frame)
        self.engine.pose_estimator.reset()
        pd = self.engine.pose_estimator.process_frame(frame, timestamp=1234.5)
        self.assertTrue(pd.is_detected)
        self.assertAlmostEqual(pd.timestamp, 1234.5, places=3)
        self.assertGreater(pd.body_length, 0.05)

    def test_pose_estimator_classifies_upright_sitting_lying(self):
        from pose_estimator import PoseEstimator

        for expected in ("upright", "sitting", "lying"):
            pd = make_pose(100.0, posture=expected)
            self.assertEqual(PoseEstimator.classify_posture(pd), expected)

    def test_fall_detector_confirms_fall_from_upright_to_lying(self):
        from fall_detector import FallDetector

        det = FallDetector()
        events = []
        for pd in build_fall_sequence(start_ts=1000.0, on_floor_seconds=3.5):
            ev = det.update(pd)
            if ev is not None:
                events.append(ev)

        self.assertGreaterEqual(len(events), 1, "Expected confirmed fall event")
        self.assertEqual(events[0].event_type, "fall")
        self.assertIn(events[0].severity, ("high", "critical"))

    def test_immobility_detector_escalates_severity_steps(self):
        from immobility_detector import ImmobilityDetector

        det = ImmobilityDetector()
        emitted = []
        for pd in build_immobility_sequence(start_ts=2000.0, duration=16.0, step=0.5):
            ev = det.update(pd)
            if ev is not None:
                emitted.append(ev.severity)

        self.assertEqual(emitted, ["low", "medium", "high", "critical"])

    def test_camera_manager_reads_synthetic_mp4_and_releases(self):
        from camera_manager import CameraManager

        mp4_path = write_synthetic_mp4(os.path.join(self._iso.temp_dir, "cam_test.mp4"), num_frames=12)
        cam = CameraManager(mp4_path)
        try:
            self.assertTrue(cam.connect(allow_fallback=False))
            ok, frm = cam.read_frame()
            self.assertTrue(ok)
            self.assertIsNotNone(frm)
            info = cam.get_info()
            self.assertEqual(info.get("status"), "connected")
        finally:
            cam.release()
        self.assertFalse(cam.is_opened())

    def test_stroke_risk_engine_process_frame_timestamp_and_shutdown(self):
        sig = inspect.signature(self.engine.process_frame)
        self.assertIn(
            "timestamp",
            sig.parameters,
            "PROJECT.md contract requires StrokeRiskEngine.process_frame(frame, timestamp=None)",
        )
        fall_img_path, _ = get_detectable_images()
        frame = cv2.imread(fall_img_path)
        res = self.engine.process_frame(frame, timestamp=5000.0)
        self.assertIn("pose_data", res)
        self.assertIn("risk_level", res)
        self.assertIn("annotated_frame", res)
        self.assertTrue(hasattr(self.engine, "environment_analyzer"))
        # Idempotent shutdown verified on a dedicated instance so cls.engine remains usable regardless of test ordering
        from stroke_risk_engine import StrokeRiskEngine

        local_eng = StrokeRiskEngine()
        local_eng.shutdown()
        local_eng.shutdown()


class TestTier1AreaBConfigDbAlertHygiene(unittest.TestCase):
    def test_config_settings_file_load_and_save_roundtrip(self):
        with IsolatedRuntime() as iso:
            import config

            self.assertTrue(hasattr(config, "SETTINGS_FILE"), "config.SETTINGS_FILE missing")
            self.assertTrue(hasattr(config, "load_settings"), "config.load_settings missing")
            self.assertTrue(hasattr(config, "save_settings"), "config.save_settings missing")
            self.assertTrue(config.SETTINGS_FILE.endswith("settings.json"))

            saved = config.save_settings(
                {
                    "patient_name": "Nguyen Van An",
                    "patient_age": "72",
                    "emergency_phone": "0901234567",
                    "immobility_timeout": 12.0,
                    "privacy_mode": True,
                    "demo_mode": True,
                    "sound_enabled": False,
                    "ntfy_topic": "test_topic_hg",
                },
                path=iso.settings_file,
            )
            self.assertTrue(os.path.isfile(iso.settings_file))
            self.assertTrue(saved["demo_mode"])

            # Mutate in-memory globals, then reload from JSON
            config.PATIENT_NAME = ""
            config.set_demo_mode(False)
            config.PRIVACY_MODE = False
            reloaded = config.load_settings(path=iso.settings_file)
            self.assertEqual(reloaded["patient_name"], "Nguyen Van An")
            self.assertEqual(reloaded["immobility_timeout"], 12.0)
            self.assertTrue(reloaded["privacy_mode"])
            self.assertTrue(reloaded["demo_mode"])
            self.assertFalse(reloaded["sound_enabled"])

    def test_config_seizure_constants_and_detectors_importable(self):
        with IsolatedRuntime():
            import config
            from neurological_detector import NeurologicalDetector
            from seizure_detector import SeizureDetector

            for name in (
                "SEIZURE_MIN_BODY_PARTS",
                "SEIZURE_WINDOW_SECONDS",
                "SEIZURE_FREQUENCY_MIN",
                "SEIZURE_HYSTERESIS",
            ):
                self.assertTrue(hasattr(config, name), f"Missing config.{name}")

            sd = SeizureDetector()
            nd = NeurologicalDetector()
            self.assertIsNotNone(sd)
            self.assertIsNotNone(nd)

    def test_database_respects_healthguard_db_path_and_crud(self):
        with IsolatedRuntime() as iso:
            import database

            # Verify fresh import-time HEALTHGUARD_DB_PATH resolution in a clean subprocess
            env = dict(os.environ)
            env["HEALTHGUARD_DB_PATH"] = iso.db_path
            env["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"import sys; sys.path.insert(0, {ASD_ROOT!r}); import database; print(database.DB_PATH)",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                os.path.normcase(os.path.abspath(proc.stdout.strip())),
                os.path.normcase(os.path.abspath(iso.db_path)),
                "database.py did not initialize DB_PATH from HEALTHGUARD_DB_PATH env var on fresh import",
            )
            sig_init = inspect.signature(database.init_db)
            self.assertIn("db_path", sig_init.parameters, "init_db(db_path=None) missing")

            database.log_event("fall", "critical", 0.94, "Tier 1 DB CRUD test")
            recent = database.get_recent_events(limit=10)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0]["event_type"], "fall")
            stats = database.get_weekly_stats()
            self.assertGreaterEqual(len(stats), 1)
            exported = database.get_all_events_for_export()
            self.assertEqual(len(exported), 1)

    def test_alert_manager_formats_and_dispatches_cleanly(self):
        with IsolatedRuntime():
            import config
            from alert_manager import AlertManager
            from models import AlertInfo, DetectionEvent

            ev = DetectionEvent(
                event_type="fall",
                confidence=0.92,
                severity="critical",
                description="Test fall event",
            )
            info = AlertInfo(event=ev, location="Phong khach", camera_id="cam_01")
            formatted = info.format_message()
            self.assertIn("\n", formatted)
            self.assertNotIn("\\n", formatted)
            self.assertIn("CRITICAL", formatted)

            config.NTFY_TOPIC = "hg_e2e_test_topic"
            config.PATIENT_NAME = "Test Patient"
            mgr = AlertManager()

            done = threading.Event()
            captured = {}

            def _fake_post(url, data=None, headers=None, timeout=None):
                captured["url"] = url
                captured["data"] = data
                captured["headers"] = headers
                done.set()

                class _Resp:
                    status_code = 200
                    text = "ok"

                return _Resp()

            with patch("requests.post", side_effect=_fake_post):
                sent = mgr.send_alert(info)
                self.assertTrue(sent)
                self.assertTrue(done.wait(timeout=3.0), "Ntfy background thread did not invoke requests.post")
            self.assertTrue(captured["url"].endswith("/hg_e2e_test_topic"))

    def test_requirements_txt_is_valid_utf8(self):
        req_path = os.path.join(ASD_ROOT, "requirements.txt")
        self.assertTrue(os.path.isfile(req_path))
        with open(req_path, "rb") as f:
            raw = f.read()
        self.assertFalse(raw.startswith((b"\xff\xfe", b"\xfe\xff")), "requirements.txt must not be UTF-16")
        self.assertEqual(raw.count(0), 0, "requirements.txt contains null bytes (UTF-16?)")
        text = raw.decode("utf-8")
        self.assertIn("Flask", text)

    def test_workspace_hygiene_e2e_hyg_1(self):
        patch_files = [
            f for f in os.listdir(ASD_ROOT)
            if f.startswith("patch") and f.endswith(".py")
        ]
        self.assertEqual(patch_files, [], f"Obsolete patch*.py files remain: {patch_files}")
        backup_html = os.path.join(ASD_ROOT, "templates", "index_backup_v2.5.html")
        self.assertFalse(os.path.exists(backup_html), "Obsolete templates/index_backup_v2.5.html still exists")

        records_dir = os.path.join(ASD_ROOT, "static", "records")
        if os.path.isdir(records_dir):
            corrupt = [
                f for f in os.listdir(records_dir)
                if f.endswith(".mp4") and os.path.getsize(os.path.join(records_dir, f)) < 1024
            ]
            self.assertEqual(corrupt, [], f"Corrupt <1024B MP4 clips found: {corrupt}")


class TestTier1AreaCDashboardApi(unittest.TestCase):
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
        self.engine.reset()
        import config

        config.set_demo_mode(False)
        config.PRIVACY_MODE = False
        config.DASHBOARD_PASSWORD = ""

    def test_dashboard_get_index_and_professional_title(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.data.decode("utf-8")
        for dom_id in ("video-stream", "risk-badge", "btn-save-settings", "quick-demo-toggle", "quick-privacy-toggle"):
            self.assertTrue(dom_id in html, f"Missing DOM element {dom_id!r} in templates/index.html")
        self.assertFalse("Người Bất An" in html, "Unprofessional title 'Người Bất An' still present in templates/index.html")

    def test_dashboard_api_status_and_events_schema(self):
        st = self.client.get("/api/status")
        self.assertEqual(st.status_code, 200)
        data = st.get_json()
        for key in ("is_running", "current_risk_level", "active_events", "event_history", "fps"):
            self.assertIn(key, data)

        ev = self.client.get("/api/events")
        self.assertEqual(ev.status_code, 200)
        ev_data = ev.get_json()
        self.assertIn("active", ev_data)
        self.assertIn("history", ev_data)

    def test_dashboard_settings_get_post_and_persistence(self):
        resp = self.client.post(
            "/api/settings",
            json={
                "patient_name": "Tran Thi Binh",
                "immobility_timeout": 14.0,
                "privacy_mode": True,
                "demo_mode": True,
                "ntfy_topic": "hg_dash_topic",
                "smtp_user": "sender@example.com",
                "smtp_pass": "secret-pass",
                "safe_zones": [{"x1": 0.1, "y1": 0.2, "x2": 0.5, "y2": 0.8, "label": "bed"}],
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["status"], "ok")

        get_resp = self.client.get("/api/settings")
        self.assertEqual(get_resp.status_code, 200)
        got = get_resp.get_json()
        self.assertEqual(got["patient_name"], "Tran Thi Binh")
        self.assertEqual(got["immobility_timeout"], 14.0)
        self.assertTrue(got["privacy_mode"])
        self.assertTrue(got["demo_mode"])
        self.assertEqual(got["smtp_pass"], "")
        self.assertTrue(got["smtp_pass_set"])
        self.assertEqual(len(got["safe_zones"]), 1)

        # Verify persisted to SETTINGS_FILE (data/settings.json)
        self.assertTrue(os.path.isfile(self._iso.settings_file), "Dashboard did not persist to SETTINGS_FILE")
        with open(self._iso.settings_file, "r", encoding="utf-8") as f:
            persisted = json.load(f)
        self.assertEqual(persisted.get("patient_name"), "Tran Thi Binh")
        self.assertTrue(persisted.get("demo_mode"), "demo_mode not persisted in settings.json")

    def test_dashboard_demo_trigger_fall_and_reset(self):
        r1 = self.client.post("/api/demo_trigger", json={"event_type": "fall"})
        self.assertEqual(r1.status_code, 200)
        frame = cv2.imread(get_detectable_images()[0])
        self.engine.process_frame(frame)
        st = self.client.get("/api/status").get_json()
        self.assertEqual(st["current_risk_level"], "critical")

        r2 = self.client.post("/api/demo_trigger", json={"event_type": "reset"})
        self.assertEqual(r2.status_code, 200)
        st2 = self.client.get("/api/status").get_json()
        self.assertEqual(st2["current_risk_level"], "normal")

    def test_dashboard_stats_and_records_endpoints(self):
        import database

        database.log_event("immobility", "high", 0.88, "stats test")
        stats = self.client.get("/api/stats")
        self.assertEqual(stats.status_code, 200)
        self.assertIsInstance(stats.get_json(), dict)

        dummy_clip = os.path.join(self._iso.records_dir, "incident_999999.mp4")
        write_synthetic_mp4(dummy_clip, num_frames=6)
        recs = self.client.get("/api/records")
        self.assertEqual(recs.status_code, 200)
        self.assertIn("/static/records/incident_999999.mp4", recs.get_json())

    def test_dashboard_export_csv_bom_and_rfc5987_header(self):
        import database

        database.log_event("fall", "critical", 0.95, "CSV export check")
        resp = self.client.get("/api/export_csv")
        self.assertEqual(resp.status_code, 200)
        cd = resp.headers.get("Content-Disposition", "")
        self.assertIn('filename="bao_cao_y_te_dot_quy.csv"', cd)
        self.assertIn("filename*=UTF-8''", cd)
        self.assertTrue(resp.data.startswith(b"\xef\xbb\xbf"), "Missing UTF-8 BOM")
        text = resp.data.decode("utf-8-sig")
        self.assertIn("Thời gian", text)
        self.assertIn("CSV export check", text)


class TestTier1AreaDDeliverablesSmoke(unittest.TestCase):
    def test_e2e_d1_1_tex_sync_and_overleaf_zip(self):
        root_tex = os.path.join(ASD_ROOT, "bao_cao_san_pham.tex")
        rep_tex = os.path.join(ASD_ROOT, "report", "bao_cao_san_pham.tex")
        zip_path = os.path.join(ASD_ROOT, "report", "Overleaf_Report_HealthGuard.zip")
        self.assertTrue(os.path.isfile(root_tex), "Missing bao_cao_san_pham.tex")
        self.assertTrue(os.path.isfile(rep_tex), "Missing report/bao_cao_san_pham.tex")
        self.assertTrue(os.path.isfile(zip_path), "Missing report/Overleaf_Report_HealthGuard.zip")

        self.assertEqual(sha256_file(root_tex), sha256_file(rep_tex), "Root and report .tex files are out of sync")
        with open(root_tex, "r", encoding="utf-8") as f:
            tex = f.read()

        with zipfile.ZipFile(zip_path, "r") as zf:
            self.assertIsNone(zf.testzip())
            names = set(zf.namelist())
            self.assertIn("bao_cao_san_pham.tex", names)
            zip_tex = zf.read("bao_cao_san_pham.tex").decode("utf-8")
            self.assertEqual(
                zip_tex.replace("\r\n", "\n"),
                tex.replace("\r\n", "\n"),
                "Overleaf zip .tex differs from root .tex",
            )
            for img in re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", tex):
                norm = img.lstrip("./")
                self.assertTrue(
                    norm in names or f"images/{norm}" in names,
                    f"Overleaf zip missing referenced image {norm}",
                )

    def test_e2e_d1_2_report_pdf_exists_valid_and_fresh(self):
        tex_path = os.path.join(ASD_ROOT, "bao_cao_san_pham.tex")
        pdf_path = os.path.join(ASD_ROOT, "report", "bao_cao_san_pham.pdf")
        self.assertTrue(os.path.isfile(pdf_path), "Missing report/bao_cao_san_pham.pdf")
        info = inspect_pdf(pdf_path)
        self.assertGreaterEqual(info["size"], 100_000)
        self.assertTrue(info["has_header"])
        self.assertTrue(info["has_eof"])
        self.assertGreaterEqual(info["page_count"], 30)
        self.assertGreaterEqual(
            os.path.getmtime(pdf_path),
            os.path.getmtime(tex_path) - 2.0,
            "report/bao_cao_san_pham.pdf is older than bao_cao_san_pham.tex",
        )

    def test_e2e_d1_3_defense_pptx_exists_and_valid_ooxml(self):
        pptx_path = os.path.join(ASD_ROOT, "report", "HealthGuard_AI_Defense.pptx")
        self.assertTrue(os.path.isfile(pptx_path), "Missing report/HealthGuard_AI_Defense.pptx")
        self.assertGreaterEqual(os.path.getsize(pptx_path), 100_000)
        info = inspect_pptx(pptx_path)
        self.assertGreaterEqual(info["slide_count"], 20)

    def test_e2e_d1_4_experiment_runner_xlsx_and_csv_exist(self):
        runner = os.path.join(ASD_ROOT, "scripts", "run_experiments.py")
        xlsx_path = os.path.join(ASD_ROOT, "report", "Bang_kiem_tra_test_thu_HealthGuard.xlsx")
        csv_path = os.path.join(ASD_ROOT, "report", "experiment_results.csv")
        self.assertTrue(os.path.isfile(runner), "Missing scripts/run_experiments.py")
        self.assertTrue(os.path.isfile(xlsx_path), "Missing report/Bang_kiem_tra_test_thu_HealthGuard.xlsx")
        self.assertTrue(os.path.isfile(csv_path), "Missing report/experiment_results.csv")

        x_info = inspect_xlsx(xlsx_path)
        self.assertGreaterEqual(len(x_info["sheet_names"]), 1)
        c_info = inspect_csv(csv_path)
        self.assertGreaterEqual(len(c_info["rows"]), 15)

    def test_e2e_d1_5_demo_end_to_end_mp4_valid(self):
        mp4_path = os.path.join(ASD_ROOT, "report", "demo_end_to_end.mp4")
        self.assertTrue(os.path.isfile(mp4_path), "Missing report/demo_end_to_end.mp4")
        self.assertGreaterEqual(os.path.getsize(mp4_path), 100_000)
        info = inspect_mp4(mp4_path, sample_frames=6)
        self.assertTrue(info["is_opened"])
        self.assertGreaterEqual(info["fps"], 10.0)
        self.assertGreaterEqual(info["frame_count"], 100)
        self.assertGreaterEqual(info["duration"], 5.0)
        self.assertGreaterEqual(info["width"], 480)
        self.assertGreaterEqual(info["height"], 360)

    def test_e2e_d1_6_course_standards_mapping_and_readme_exist(self):
        mapping = os.path.join(ASD_ROOT, "COURSE_STANDARDS_MAPPING.md")
        readme = os.path.join(ASD_ROOT, "README.md")
        self.assertTrue(os.path.isfile(mapping), "Missing COURSE_STANDARDS_MAPPING.md")
        self.assertTrue(os.path.isfile(readme), "Missing README.md")
        self.assertGreaterEqual(os.path.getsize(mapping), 1500)
        self.assertGreaterEqual(os.path.getsize(readme), 1500)
        with open(mapping, "r", encoding="utf-8") as f:
            self.assertTrue(len(f.read()) >= 1500)
        with open(readme, "r", encoding="utf-8") as f:
            self.assertTrue(len(f.read()) >= 1500)
