"""Tier 2: Boundary, corner, negative & Drive rubric compliance tests."""

from __future__ import annotations

import base64
import inspect
import os
import re
import subprocess
import sys
import unittest

import cv2
import numpy as np

from tests_e2e.fixtures import build_fall_sequence, make_pose
from tests_e2e.inspectors import (
    inspect_pdf,
    inspect_pptx,
    inspect_xlsx,
    parse_weighted_score_tables,
)
from tests_e2e.isolation import ASD_ROOT, IsolatedRuntime, preserve_sys_argv


class TestTier2AreaAPoseDetectorBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._iso = IsolatedRuntime()
        cls._iso.__enter__()
        from pose_estimator import PoseEstimator

        cls.pose_est = PoseEstimator()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.pose_est.close()
        finally:
            cls._iso.__exit__(None, None, None)

    def setUp(self):
        self.pose_est.reset()

    def test_pose_estimator_handles_all_black_and_tiny_frames(self):
        black = np.zeros((480, 640, 3), dtype=np.uint8)
        tiny = np.zeros((32, 32, 3), dtype=np.uint8)
        pd_b = self.pose_est.process_frame(black)
        pd_t = self.pose_est.process_frame(tiny)
        self.assertFalse(pd_b.is_detected)
        self.assertFalse(pd_t.is_detected)
        self.assertEqual(pd_b.posture, "unknown")

    def test_fall_detector_rejects_slow_sitting_below_velocity_threshold(self):
        from fall_detector import FallDetector

        det = FallDetector()
        events = []
        # Slow controlled descent from y=0.40 to y=0.56 over 1.2s (~0.2 L/s)
        for i in range(15):
            cy = 0.40 + min(0.16, i * 0.015)
            posture = "upright" if i < 6 else "sitting"
            ev = det.update(make_pose(100.0 + i * 0.1, posture=posture, cy=cy))
            if ev is not None:
                events.append(ev)
        self.assertEqual(events, [], "Slow sitting should not trigger a fall")

    def test_fall_detector_cancels_on_quick_getup_before_recovery_timeout(self):
        from fall_detector import FallDetector

        det = FallDetector()
        # Rapid drop then immediate recovery upright for >= 1.2s before 3.0s recovery timeout
        seq = build_fall_sequence(start_ts=100.0, on_floor_seconds=0.8)
        last_ts = seq[-1].timestamp
        for i in range(1, 8):
            seq.append(make_pose(last_ts + i * 0.25, posture="upright", cy=0.40))
        events = [det.update(pd) for pd in seq]
        events = [e for e in events if e is not None]
        self.assertEqual(events, [], "Getting up quickly should cancel pending fall")
        self.assertEqual(det.state, "STANDING")

    def test_fall_detector_lost_person_triggers_after_fall_lost_timeout(self):
        from fall_detector import FallDetector

        det = FallDetector()
        seq = build_fall_sequence(start_ts=200.0, on_floor_seconds=0.5)
        last_ts = seq[-1].timestamp
        # Person disappears after landing on floor; alert should fire after FALL_LOST_TIMEOUT (5s)
        events = [det.update(pd) for pd in seq]
        events.append(det.update(make_pose(last_ts + 5.5, is_detected=False)))
        found = [e for e in events if e is not None]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].event_type, "fall")
        self.assertEqual(found[0].severity, "critical")

    def test_immobility_detector_resets_when_movement_exceeds_threshold(self):
        from immobility_detector import ImmobilityDetector

        det = ImmobilityDetector()
        self.assertIsNone(det.update(make_pose(10.0, posture="lying", cx=0.45, cy=0.80)))
        # Still immobile at +2.0s
        self.assertIsNone(det.update(make_pose(12.0, posture="lying", cx=0.45, cy=0.80)))
        # Significant movement >= 0.08 L at +2.5s -> resets anchor to t=12.5
        self.assertIsNone(det.update(make_pose(12.5, posture="lying", cx=0.60, cy=0.80)))
        # At +3.5s (only 1.0s since reset), must NOT emit low yet
        self.assertIsNone(det.update(make_pose(13.5, posture="lying", cx=0.60, cy=0.80)))
        # At +16.0s (3.5s since reset), emits low
        ev = det.update(make_pose(16.0, posture="lying", cx=0.60, cy=0.80))
        self.assertIsNotNone(ev)
        self.assertEqual(ev.severity, "low")

    def test_environment_analyzer_on_top_margin_vs_floor_in_front_of_bed(self):
        with IsolatedRuntime():
            import time as _time
            from unittest.mock import patch
            import config
            from environment_analyzer import EnvironmentAnalyzer

            config.FURNITURE_DETECTION_ENABLED = True
            ea = EnvironmentAnalyzer()
            try:
                dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
                on_bed = make_pose(10.0, posture="lying", cx=0.5, cy=0.45)
                with patch.object(ea, "detect_furniture", return_value=[(0.2, 0.2, 0.6, 0.5)]):
                    # First call triggers async furniture refresh; poll briefly until cache populates
                    res_bed = ea.analyze(dummy_frame, on_bed, timestamp=10.0)
                    deadline = _time.time() + 2.0
                    while not res_bed["suppress_alert"] and _time.time() < deadline:
                        _time.sleep(0.01)
                        res_bed = ea.analyze(dummy_frame, on_bed, timestamp=10.1)
                    self.assertTrue(res_bed["suppress_alert"])

                    # Lying ON FLOOR below/in front of bed (y=0.85 > 0.70): must NOT suppress
                    on_floor = make_pose(11.0, posture="lying", cx=0.5, cy=0.85)
                    res_floor = ea.analyze(dummy_frame, on_floor, timestamp=11.0)
                    self.assertFalse(res_floor["suppress_alert"])
            finally:
                ea.close()


class TestTier2AreaBConfigDbAlertCliGuiBoundaries(unittest.TestCase):
    def test_config_immobility_timeout_clamping_and_non_finite_rejection(self):
        with IsolatedRuntime():
            import config

            config.apply_immobility_timeout(0.5)
            self.assertEqual(config.USER_IMMOBILITY_TIMEOUT, 3.0)
            config.apply_immobility_timeout(999.0)
            self.assertEqual(config.USER_IMMOBILITY_TIMEOUT, 300.0)
            with self.assertRaises((ValueError, TypeError)):
                config.apply_immobility_timeout(float("nan"))
            with self.assertRaises((ValueError, TypeError)):
                config.apply_immobility_timeout(float("inf"))

    def test_database_empty_queries_and_explicit_db_path_contract(self):
        with IsolatedRuntime() as iso:
            import database

            sig = inspect.signature(database.log_event)
            self.assertIn("db_path", sig.parameters, "PROJECT.md requires log_event(..., db_path=None)")
            self.assertEqual(database.get_recent_events(), [])
            self.assertEqual(database.get_weekly_stats(), {})
            self.assertEqual(database.get_all_events_for_export(), [])

            alt_db = os.path.join(iso.temp_dir, "alt.db")
            database.init_db(db_path=alt_db)
            database.log_event("fall", "high", 0.85, "alt db row", db_path=alt_db)
            self.assertEqual(len(database.get_recent_events(db_path=alt_db)), 1)
            self.assertEqual(len(database.get_recent_events(db_path=iso.db_path)), 0)

    def test_alert_manager_cooldown_blocks_same_allows_escalation_and_empty_noop(self):
        with IsolatedRuntime():
            import config
            from alert_manager import AlertManager
            from models import AlertInfo, DetectionEvent

            mgr = AlertManager()
            ev_high = DetectionEvent(event_type="immobility", confidence=0.8, severity="high", description="h")
            # No Ntfy and no SMTP configured -> returns False
            self.assertFalse(mgr.send_alert(AlertInfo(event=ev_high)))

            config.NTFY_TOPIC = "test_cooldown_topic"
            from unittest.mock import patch

            with patch("requests.post") as mock_post:
                mock_post.return_value.status_code = 200
                self.assertTrue(mgr.send_alert(AlertInfo(event=ev_high)))
                # Same severity within cooldown -> blocked
                self.assertFalse(mgr.send_alert(AlertInfo(event=ev_high)))
                # Higher severity ('critical') bypasses cooldown
                ev_crit = DetectionEvent(event_type="immobility", confidence=0.95, severity="critical", description="c")
                self.assertTrue(mgr.send_alert(AlertInfo(event=ev_crit)))

    def test_camera_manager_invalid_source_without_fallback_returns_false(self):
        with IsolatedRuntime() as iso:
            from camera_manager import CameraManager

            missing_mp4 = os.path.join(iso.temp_dir, "does_not_exist_999.mp4")
            cam = CameraManager(missing_mp4)
            try:
                self.assertFalse(cam.connect(allow_fallback=False))
                self.assertFalse(cam.is_opened())
            finally:
                cam.release()

    def test_gui_app_source_contract_and_webview_argv_isolation(self):
        with preserve_sys_argv():
            proc = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys; sys.path.insert(0, r'" + ASD_ROOT + "'); "
                        "before=list(sys.argv); import webview_app, gui_app; "
                        "print('WEBVIEW_MUTATED:', len(sys.argv) > len(before)); "
                        "print('HAS_STOP:', hasattr(gui_app.StrokeDetectionApp, 'stop_system'))"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("WEBVIEW_MUTATED: False", proc.stdout)
            self.assertIn("HAS_STOP: True", proc.stdout)

    def test_main_cli_invalid_flag_and_missing_source_clean_exit(self):
        bad = subprocess.run(
            [sys.executable, os.path.join(ASD_ROOT, "main.py"), "--unknown-bad-flag"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(bad.returncode, 2)

        with IsolatedRuntime() as iso:
            missing_src = os.path.join(iso.temp_dir, "nonexistent_source.mp4")
            # Run main.main() in isolated subprocess with LOG_FILE redirected to temp_dir
            code = (
                "import os, sys, config; "
                f"config.LOG_FILE = {iso.log_file!r}; "
                f"config.BASE_DIR = {iso.temp_dir!r}; "
                "import main; "
                f"sys.argv = ['main.py', '--source', {missing_src!r}, '--no-display']; "
                "main.main()"
            )
            env = dict(os.environ)
            env["HEALTHGUARD_DB_PATH"] = iso.db_path
            env["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
            proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)


class TestTier2AreaCDashboardSecurityValidation(unittest.TestCase):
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
        config.DASHBOARD_PASSWORD = ""

    def test_dashboard_basic_auth_blocks_unauth_and_wrong_password(self):
        import config

        config.DASHBOARD_PASSWORD = "hg_secret_password"
        try:
            self.assertEqual(self.client.get("/").status_code, 401)
            self.assertEqual(self.client.get("/api/status").status_code, 401)
            wrong = base64.b64encode(b"admin:wrong").decode("ascii")
            self.assertEqual(
                self.client.get("/api/status", headers={"Authorization": f"Basic {wrong}"}).status_code,
                401,
            )
            good = base64.b64encode(b"admin:hg_secret_password").decode("ascii")
            self.assertEqual(
                self.client.get("/api/status", headers={"Authorization": f"Basic {good}"}).status_code,
                200,
            )
        finally:
            config.DASHBOARD_PASSWORD = ""

    def test_dashboard_post_settings_rejects_invalid_payloads_and_timeouts(self):
        self.assertEqual(self.client.post("/api/settings", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/settings", data="[]", content_type="application/json").status_code, 400)
        for bad_val in (0, -5, "not-a-number", None):
            resp = self.client.post("/api/settings", json={"immobility_timeout": bad_val})
            self.assertEqual(resp.status_code, 400, f"Expected 400 for immobility_timeout={bad_val!r}")

    def test_dashboard_settings_never_leaks_smtp_pass_and_supports_clear(self):
        self.client.post("/api/settings", json={"smtp_pass": "TopSecret123"})
        got = self.client.get("/api/settings").get_json()
        self.assertEqual(got["smtp_pass"], "")
        self.assertTrue(got["smtp_pass_set"])

        self.client.post("/api/settings", json={"clear_smtp_pass": True})
        got2 = self.client.get("/api/settings").get_json()
        self.assertEqual(got2["smtp_pass"], "")
        self.assertFalse(got2["smtp_pass_set"])

    def test_dashboard_export_csv_prevents_formula_injection(self):
        import database

        database.log_event("=CMD()", "high", 0.9, "+1+1; @SUM(A1:A2); -2*3")
        resp = self.client.get("/api/export_csv")
        self.assertEqual(resp.status_code, 200)
        text = resp.data.decode("utf-8-sig")
        self.assertIn("'=CMD()", text)
        self.assertIn("'+1+1", text)

    def test_dashboard_demo_trigger_handles_unknown_and_missing_engine(self):
        from dashboard import create_app

        r = self.client.post("/api/demo_trigger", json={"event_type": "unknown_ev"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.engine.get_status().current_risk_level, "normal")

        none_client = create_app(None).test_client()
        self.assertEqual(none_client.post("/api/demo_trigger", json={"event_type": "fall"}).status_code, 400)


class TestTier2AreaDRubricCompliance(unittest.TestCase):
    def _read_tex(self) -> str:
        tex_path = os.path.join(ASD_ROOT, "bao_cao_san_pham.tex")
        self.assertTrue(os.path.isfile(tex_path), "Missing bao_cao_san_pham.tex")
        with open(tex_path, "r", encoding="utf-8") as f:
            return f.read()

    def test_e2e_rpt_1_zero_placeholders_in_tex_and_pdf(self):
        tex = self._read_tex()
        bad_tokens = (
            "NGUYỄN VĂN A",
            "TRẦN VĂN B",
            "NGUYỄN VĂN C",
            "2023xxxx",
            "Thành viên A",
            "Thành viên B",
            "TODO",
            "FIXME",
            "??",
        )
        found = [tok for tok in bad_tokens if tok in tex]
        self.assertEqual(found, [], f"Unresolved placeholder tokens in bao_cao_san_pham.tex: {found}")

        pdf_path = os.path.join(ASD_ROOT, "report", "bao_cao_san_pham.pdf")
        self.assertTrue(os.path.isfile(pdf_path), "Missing report/bao_cao_san_pham.pdf")
        pdf_info = inspect_pdf(pdf_path)
        self.assertFalse(b"2023xxxx" in pdf_info["combined_bytes"], "Placeholder 2023xxxx present in PDF")
        for tok in bad_tokens:
            self.assertFalse(tok in pdf_info["extracted_text"], f"Placeholder {tok} found in PDF text")

    def test_e2e_rpt_2_required_drive_sections_and_transfer_function(self):
        tex = self._read_tex()
        for sec in (
            "Giới thiệu ý tưởng",
            "Phân tích chức năng",
            "Lựa chọn phương án kỹ thuật",
            "Thiết kế",
            "Thử nghiệm",
            "Thực nghiệm",
            "Kết luận",
        ):
            self.assertRegex(tex, rf"\\section\{{[^}}]*{re.escape(sec)}", f"Missing section: {sec}")

        self.assertRegex(tex, r"Hàm truyền đạt", "Missing 'Hàm truyền đạt' subsection")
        self.assertRegex(tex, r"O\s*=\s*f\s*\(\s*I\s*\)", "Missing explicit O = f(I) transfer notation")
        self.assertRegex(tex, r"4W\s*\+?\s*1H|What|Ở đâu|Khi nào", "Missing 4W+1H analysis")

    def test_e2e_rpt_3_smart_plan_table_date_columns_and_assignees(self):
        tex = self._read_tex()
        block = None
        for m in re.finditer(r"\\begin\{(table|longtable)\}.*?\\end\{\1\}", tex, re.S):
            if r"\label{tab:plan}" in m.group(0):
                block = m.group(0)
                break
        self.assertIsNotNone(block, "Missing tab:plan table block")
        self.assertRegex(block, r"Ngày bắt đầu|Bắt đầu", "tab:plan missing Start Date column")
        self.assertRegex(block, r"Kế hoạch kết thúc|Ngày kết thúc", "tab:plan missing End Date column")
        dates = re.findall(r"\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}", block)
        self.assertGreaterEqual(len(dates), 4, "tab:plan missing concrete SMART date tokens")
        self.assertNotIn("Thành viên A", block)
        self.assertNotIn("Thành viên B", block)

    def test_e2e_rpt_4_power_vs_data_colors_and_legend_in_diagrams(self):
        tex = self._read_tex()
        for fig_label in ("fig:block_diagram", "fig:wiring"):
            fig_block = None
            for m in re.finditer(r"\\begin\{figure\}.*?\\end\{figure\}", tex, re.S):
                if f"\\label{{{fig_label}}}" in m.group(0):
                    fig_block = m.group(0)
                    break
            self.assertIsNotNone(fig_block, f"Missing figure {fig_label}")
            self.assertRegex(
                fig_block,
                r"pwr|power|red|orange|Nguồn",
                f"{fig_label} missing distinct power path color/style",
            )
            self.assertRegex(
                fig_block,
                r"data|blue|teal|cyan|Dữ liệu",
                f"{fig_label} missing distinct data path color/style",
            )
            self.assertRegex(
                fig_block,
                r"Chú giải|Legend|Đường nguồn|Cấp nguồn",
                f"{fig_label} missing power-vs-data legend",
            )

    def test_e2e_rpt_5_weighted_objective_tables_arithmetic_and_winner(self):
        tex = self._read_tex()
        tables = parse_weighted_score_tables(tex)
        self.assertGreaterEqual(len(tables), 5, f"Expected >=5 weighted tables, found {len(tables)}")
        for tbl in tables:
            self.assertGreaterEqual(len(tbl["candidates"]), 2, f"{tbl['label']} needs >=2 candidates")
            self.assertAlmostEqual(tbl["weight_sum"], 1.0, delta=0.015, msg=f"{tbl['label']} weights sum != 1.0")
            for cand in tbl["candidates"]:
                self.assertAlmostEqual(
                    cand["reported_total"],
                    cand["computed_total"],
                    delta=0.02,
                    msg=(
                        f"{tbl['label']} candidate {cand['name']}: reported {cand['reported_total']} "
                        f"!= computed {cand['computed_total']:.3f}"
                    ),
                )
            best_val = max(c["computed_total"] for c in tbl["candidates"])
            winners = [c for c in tbl["candidates"] if c["is_underlined"]]
            self.assertEqual(len(winners), 1, f"{tbl['label']} should underline exactly 1 winner")
            self.assertAlmostEqual(winners[0]["computed_total"], best_val, delta=0.02)

    def test_e2e_rpt_6_baseline_competitor_comparison_table(self):
        tex = self._read_tex()
        sec5_pos = tex.find(r"\section{Thử nghiệm}")
        sec7_pos = tex.find(r"\section{Kết luận}")
        self.assertNotEqual(sec5_pos, -1, "Missing Section 5 in bao_cao_san_pham.tex")
        sec5_6 = tex[sec5_pos:sec7_pos] if sec7_pos != -1 else tex[sec5_pos:]
        matched_table = False
        for m in re.finditer(r"\\begin\{(table|longtable)\}.*?\\end\{\1\}", sec5_6, re.S):
            blk = m.group(0)
            if re.search(r"(Threshold-only|Single-frame|Baseline|Apple Watch|Radar|Camera AI|Phương pháp|Giải pháp)", blk, re.I) and re.search(r"\d+[.,]\d+|\d+\s*%", blk):
                matched_table = True
                break
        self.assertTrue(
            matched_table,
            "Sections 5-6 missing quantitative baseline/competitor comparison table",
        )

    def test_e2e_rpt_7_zero_broken_refs_and_decodable_images(self):
        tex = self._read_tex()
        refs = set(re.findall(r"\\ref\{([^}]+)\}", tex))
        labels = set(re.findall(r"\\label\{([^}]+)\}", tex))
        self.assertEqual(sorted(refs - labels), [], f"Dangling \\ref targets: {sorted(refs - labels)}")

        imgs = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", tex)
        self.assertGreaterEqual(len(imgs), 4)
        for img in imgs:
            norm = img.lstrip("./")
            candidates = (
                os.path.join(ASD_ROOT, "report", "images", norm),
                os.path.join(ASD_ROOT, "report", norm),
                os.path.join(ASD_ROOT, norm),
            )
            actual = next((c for c in candidates if os.path.isfile(c)), candidates[0])
            self.assertTrue(os.path.isfile(actual), f"Missing image {img}")
            arr = cv2.imread(actual)
            self.assertIsNotNone(arr, f"Unreadable image {actual}")
            self.assertGreater(arr.shape[0], 0)
            self.assertGreater(arr.shape[1], 0)

    def test_e2e_ppt_1_defense_pptx_sections_and_no_placeholders(self):
        pptx_path = os.path.join(ASD_ROOT, "report", "HealthGuard_AI_Defense.pptx")
        self.assertTrue(os.path.isfile(pptx_path), "Missing report/HealthGuard_AI_Defense.pptx")
        info = inspect_pptx(pptx_path)
        self.assertGreaterEqual(info["slide_count"], 25)
        full = info["full_text"]
        for bad in (
            "NGUYỄN VĂN A",
            "TRẦN VĂN B",
            "NGUYỄN VĂN C",
            "2023xxxx",
            "Thành viên A",
            "Thành viên B",
            "TODO",
            "FIXME",
            "??",
            "Nhúng nhi đồng",
        ):
            self.assertFalse(bad in full, f"Placeholder {bad!r} found in Defense PPTX")

        last_idx = -1
        for sec_kw in (
            "Giới thiệu",
            "Phân tích chức năng",
            "Lập kế hoạch",
            "Lựa chọn phương án",
            "Thiết kế",
            "Thử nghiệm",
            "Thực nghiệm",
            "Kết luận",
        ):
            found_idx = next(
                (idx for idx, s_txt in enumerate(info["slides_text"]) if idx >= max(0, last_idx) and sec_kw in s_txt),
                None,
            )
            self.assertIsNotNone(found_idx, f"Defense PPTX missing ordered section keyword: {sec_kw}")
            last_idx = found_idx

    def test_e2e_ppt_2_defense_pptx_tables_media_and_video(self):
        pptx_path = os.path.join(ASD_ROOT, "report", "HealthGuard_AI_Defense.pptx")
        self.assertTrue(os.path.isfile(pptx_path), "Missing report/HealthGuard_AI_Defense.pptx")
        info = inspect_pptx(pptx_path)
        self.assertGreaterEqual(info["table_count"], 8, "Defense PPTX needs >= 8 tables")
        self.assertGreaterEqual(len(info["image_media"]), 4, "Defense PPTX needs >= 4 embedded images")
        self.assertGreaterEqual(
            len(info["video_rels"]),
            1,
            "Defense PPTX missing embedded or linked video relationship in slide .rels",
        )
        for vrel in info["video_rels"]:
            if vrel.get("target_mode", "Internal") != "External":
                tgt = vrel.get("target", "").replace("../", "ppt/").lstrip("/")
                self.assertIn(tgt, info["media_files"], f"Internal PPTX video target missing from media_files: {tgt}")

    def test_e2e_exp_1_xlsx_drive_schema_compliance(self):
        xlsx_path = os.path.join(ASD_ROOT, "report", "Bang_kiem_tra_test_thu_HealthGuard.xlsx")
        self.assertTrue(os.path.isfile(xlsx_path), "Missing report/Bang_kiem_tra_test_thu_HealthGuard.xlsx")
        info = inspect_xlsx(xlsx_path)
        self.assertGreaterEqual(len(info["sheet_names"]), 1)
        first_sheet = info["sheets"][info["sheet_names"][0]]
        flat = "\n".join(" | ".join(r) for r in first_sheet)
        self.assertRegex(flat, r"nhân tố|đầu vào cố định|Fixed", "XLSX missing fixed-input metadata block")
        self.assertIn("Trường hợp", flat)
        self.assertIn("Lần đo", flat)

        # Count non-empty measurement rows after the header row containing Trường hợp
        header_idx = next((i for i, r in enumerate(first_sheet) if any("Trường hợp" in c for c in r)), None)
        self.assertIsNotNone(header_idx)
        header_row = first_sheet[header_idx]
        gt_col = next(
            (i for i, c in enumerate(header_row) if re.search(r"Thực tế|Nhãn chuẩn|Ground Truth|Kỳ vọng", c, re.I)),
            None,
        )
        self.assertIsNotNone(gt_col, f"Header row missing Ground Truth/Reference column: {header_row}")
        data_rows = [r for r in first_sheet[header_idx + 1 :] if any(c.strip() for c in r)]
        self.assertGreaterEqual(len(data_rows), 9, "Expected >= 9 multi-case x multi-trial rows")
        self.assertTrue(
            any(gt_col < len(r) and r[gt_col].strip() for r in data_rows),
            "Ground Truth column in XLSX has no non-empty values",
        )

    def test_e2e_map_1_course_standards_mapping_and_readme_links(self):
        mapping_path = os.path.join(ASD_ROOT, "COURSE_STANDARDS_MAPPING.md")
        readme_path = os.path.join(ASD_ROOT, "README.md")
        self.assertTrue(os.path.isfile(mapping_path), "Missing COURSE_STANDARDS_MAPPING.md")
        self.assertTrue(os.path.isfile(readme_path), "Missing README.md")

        with open(mapping_path, "r", encoding="utf-8") as f:
            mapping = f.read()
        for tok in (
            "1.jpg",
            "2.jpg",
            "3.jpg",
            "4.jpg",
            "Bảng kiểm tra test thử.xlsx",
            "Mau bao cao BTL.docx",
            "Nhúng nhi đồng 1.pptx",
            "Bài tập tuần 5",
            "Nhúng-Nhi-Đồng",
            "SmartHome",
            "SMART",
        ):
            self.assertIn(tok, mapping, f"COURSE_STANDARDS_MAPPING.md missing Drive reference: {tok}")
        self.assertRegex(mapping, r"O\s*=\s*f\s*\(\s*I\s*\)|Hàm truyền đạt")
        self.assertRegex(mapping, r"u\s*=")

        with open(readme_path, "r", encoding="utf-8") as f:
            readme = f.read()
        for target in (
            "bao_cao_san_pham.pdf",
            "HealthGuard_AI_Defense.pptx",
            "run_experiments.py",
            "COURSE_STANDARDS_MAPPING.md",
        ):
            self.assertIn(target, readme, f"README.md missing deliverable reference: {target}")
