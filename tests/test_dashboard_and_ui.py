"""Milestone M2 Unit & Integration Tests: Web Dashboard, Desktop UI, CLI & Hygiene."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.test_core_engine import ConfigIsolationMixin


class TestWebDashboardAndUI(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        from dashboard import create_app
        from stroke_risk_engine import StrokeRiskEngine

        self.engine = StrokeRiskEngine()
        self.app = create_app(self.engine)
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            if hasattr(self, "engine") and self.engine is not None:
                self.engine.shutdown()
        finally:
            self._teardown_isolation()

    def test_index_route_and_clean_title(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.data.decode("utf-8")
        self.assertIn("HealthGuard AI", html)
        self.assertFalse("Người Bất An" in html)

    def test_settings_safe_zones_and_json_persistence(self):
        import config

        zones = [{"x1": 0.15, "y1": 0.25, "x2": 0.65, "y2": 0.85, "label": "bed"}]
        r = self.client.post(
            "/api/settings",
            json={
                "patient_name": "Bệnh Nhân M2",
                "patient_age": "68",
                "emergency_phone": "0912345678",
                "immobility_timeout": 15.0,
                "privacy_mode": True,
                "demo_mode": True,
                "sound_enabled": False,
                "ntfy_topic": "m2_topic",
                "smtp_user": "m2@example.com",
                "smtp_pass": "m2_secret",
                "safe_zones": zones,
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.engine.environment_analyzer.safe_zones, zones)

        got = self.client.get("/api/settings").get_json()
        self.assertEqual(got["patient_name"], "Bệnh Nhân M2")
        self.assertEqual(got["immobility_timeout"], 15.0)
        self.assertTrue(got["privacy_mode"])
        self.assertTrue(got["demo_mode"])
        self.assertFalse(got["sound_enabled"])
        self.assertEqual(got["smtp_pass"], "")
        self.assertTrue(got["smtp_pass_set"])
        self.assertEqual(got["safe_zones"], zones)

        self.assertTrue(os.path.isfile(config.SETTINGS_FILE))
        with open(config.SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["patient_name"], "Bệnh Nhân M2")

    def test_export_csv_rfc5987_bom_and_negative_timestamp(self):
        import database

        database.log_event("fall", "critical", 0.96, "=SUM(1,2) Fall on floor", timestamp=-5.0)
        resp = self.client.get("/api/export_csv")
        self.assertEqual(resp.status_code, 200)
        cd = resp.headers.get("Content-Disposition", "")
        self.assertIn('filename="bao_cao_y_te_dot_quy.csv"', cd)
        self.assertIn("filename*=UTF-8''", cd)
        self.assertTrue(resp.data.startswith(b"\xef\xbb\xbf"))
        text = resp.data.decode("utf-8-sig")
        self.assertIn("'=SUM(1,2) Fall on floor", text)

    def test_basic_auth_protection(self):
        import config

        try:
            config.DASHBOARD_PASSWORD = "m2_password"
            self.assertEqual(self.client.get("/api/status").status_code, 401)
            token = base64.b64encode(b"admin:m2_password").decode("ascii")
            ok = self.client.get("/api/status", headers={"Authorization": f"Basic {token}"})
            self.assertEqual(ok.status_code, 200)
        finally:
            config.DASHBOARD_PASSWORD = ""
            config.DASHBOARD_PASS = ""

    def test_webview_import_does_not_mutate_sys_argv_and_gui_shutdown_contract(self):
        code = (
            f"import sys; sys.path.insert(0, {REPO_ROOT!r}); "
            "before = list(sys.argv); import webview_app, gui_app; "
            "assert sys.argv == before, f'sys.argv mutated: {sys.argv}'; "
            "assert hasattr(gui_app.StrokeDetectionApp, 'stop_system'); "
            "print('OK')"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_workspace_hygiene(self):
        patch_files = [f for f in os.listdir(REPO_ROOT) if f.startswith("patch") and f.endswith(".py")]
        self.assertEqual(patch_files, [])
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, "templates", "index_backup_v2.5.html")))


if __name__ == "__main__":
    unittest.main()
