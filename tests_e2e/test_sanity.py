"""Sanity self-checks for the E2E harness (--sanity). Must pass independently of M1-M4."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import zipfile
import zlib

from tests_e2e.fixtures import (
    build_fall_sequence,
    build_immobility_sequence,
    make_pose,
    write_synthetic_mp4,
)
from tests_e2e.inspectors import (
    inspect_csv,
    inspect_mp4,
    inspect_pdf,
    inspect_pptx,
    inspect_xlsx,
)
from tests_e2e.isolation import (
    ASD_ROOT,
    IsolatedRuntime,
    assert_protected_paths_unchanged,
    snapshot_protected_paths,
)
from tests_e2e.run_e2e import build_json_report


class TestSanityHarness(unittest.TestCase):
    def test_venv_core_imports_available(self):
        import cv2
        import flask
        import mediapipe
        import numpy
        import requests

        self.assertTrue(hasattr(cv2, "VideoCapture"))
        self.assertTrue(hasattr(mediapipe, "Image"))
        self.assertTrue(hasattr(flask, "Flask"))
        self.assertTrue(hasattr(numpy, "ndarray"))
        self.assertTrue(hasattr(requests, "post"))

    def test_isolated_runtime_blocks_workspace_mutation(self):
        snap_before = snapshot_protected_paths()
        with IsolatedRuntime() as iso:
            import config
            import database

            self.assertTrue(config.BASE_DIR.startswith(iso.temp_dir))
            self.assertTrue(config.ASSETS_DIR.startswith(ASD_ROOT))
            self.assertEqual(database.DB_PATH, iso.db_path)

            database.log_event("fall", "high", 0.9, "sanity isolation test")
            rows = database.get_recent_events(limit=5)
            self.assertEqual(len(rows), 1)

            if hasattr(config, "save_settings"):
                config.save_settings({"patient_name": "Sanity Patient", "demo_mode": True}, path=iso.settings_file)
                self.assertTrue(os.path.isfile(iso.settings_file))
            else:
                config.PATIENT_NAME = "Sanity Patient"
                config.save_user_settings()
                self.assertTrue(os.path.isfile(iso.user_settings_file))

            dummy_rec = os.path.join(config.BASE_DIR, "static", "records", "sanity_dummy.mp4")
            with open(dummy_rec, "wb") as f:
                f.write(b"dummy")

            with open(config.LOG_FILE, "w", encoding="utf-8") as f:
                f.write("sanity log line\n")

        assert_protected_paths_unchanged(snap_before)

    def test_pure_stdlib_xlsx_and_pptx_inspectors_on_temp_zips(self):
        with tempfile.TemporaryDirectory(prefix="hg_sanity_ooxml_") as tmp:
            xlsx_path = os.path.join(tmp, "sample.xlsx")
            with zipfile.ZipFile(xlsx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
                zf.writestr(
                    "xl/workbook.xml",
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/sharedStrings.xml",
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">'
                    "<si><t>Trường hợp</t></si><si><t>Lần đo</t></si></sst>",
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    "<sheetData>"
                    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                    '<row r="2"><c r="A2"><v>1</v></c><c r="B2"><v>5</v></c></row>'
                    "</sheetData></worksheet>",
                )

            x_info = inspect_xlsx(xlsx_path)
            self.assertEqual(x_info["sheet_names"], ["Sheet1"])
            self.assertEqual(x_info["sheets"]["Sheet1"][0], ["Trường hợp", "Lần đo"])
            self.assertEqual(x_info["sheets"]["Sheet1"][1], ["1", "5"])

            pptx_path = os.path.join(tmp, "sample.pptx")
            with zipfile.ZipFile(pptx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
                zf.writestr("ppt/presentation.xml", '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>')
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    "<p:cSld><p:spTree><a:t>I. Giới thiệu</a:t><a:tbl/></p:spTree></p:cSld></p:sld>",
                )
                zf.writestr(
                    "ppt/slides/slide2.xml",
                    '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    "<p:cSld><p:spTree><a:t>VII. Thực nghiệm</a:t><p:videoFile/></p:spTree></p:cSld></p:sld>",
                )
                zf.writestr(
                    "ppt/slides/_rels/slide2.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/video" '
                    'Target="../media/demo.mp4"/></Relationships>',
                )
                zf.writestr("ppt/media/image1.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
                zf.writestr("ppt/media/demo.mp4", b"\x00" * 128)

            p_info = inspect_pptx(pptx_path)
            self.assertEqual(p_info["slide_count"], 2)
            self.assertEqual(p_info["table_count"], 1)
            self.assertIn("I. Giới thiệu", p_info["full_text"])
            self.assertEqual(len(p_info["image_media"]), 1)
            self.assertEqual(len(p_info["video_rels"]), 1)
            self.assertTrue(p_info["has_video_xml"])

    def test_pure_stdlib_pdf_mp4_and_csv_inspectors_on_temp_artifacts(self):
        with tempfile.TemporaryDirectory(prefix="hg_sanity_media_") as tmp:
            # 1. Synthetic PDF with compressed /ObjStm containing 2 /Type /Page markers
            obj_stm = zlib.compress(b"1 0 obj << /Type /Page >> endobj\n2 0 obj << /Type /Page >> endobj\n(HealthGuard AI)")
            pdf_bytes = (
                b"%PDF-1.7\n3 0 obj << /Type /ObjStm /Length "
                + str(len(obj_stm)).encode()
                + b" >>\nstream\n"
                + obj_stm
                + b"\nendstream\nendobj\n%%EOF\n"
            )
            pdf_path = os.path.join(tmp, "sample.pdf")
            with open(pdf_path, "wb") as f:
                f.write(pdf_bytes)
            pdf_info = inspect_pdf(pdf_path)
            self.assertTrue(pdf_info["has_header"])
            self.assertTrue(pdf_info["has_eof"])
            self.assertEqual(pdf_info["page_count"], 2)
            self.assertIn("HealthGuard AI", pdf_info["extracted_text"])

            # 2. Synthetic MP4
            mp4_path = write_synthetic_mp4(os.path.join(tmp, "sample.mp4"), num_frames=16, fps=10.0)
            mp4_info = inspect_mp4(mp4_path, sample_frames=6, run_pose=False)
            self.assertTrue(mp4_info["is_opened"])
            self.assertGreaterEqual(mp4_info["frame_count"], 16)
            self.assertGreater(mp4_info["min_std"], 5.0)
            self.assertGreater(mp4_info["moving_pairs"], 0)

            # 3. Synthetic BOM CSV
            csv_path = os.path.join(tmp, "sample.csv")
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                f.write("Thời gian,Loại Sự Cố\n2026-11-19,FALL\n")
            csv_info = inspect_csv(csv_path)
            self.assertTrue(csv_info["has_bom"])
            self.assertEqual(csv_info["header"], ["Thời gian", "Loại Sự Cố"])
            self.assertEqual(len(csv_info["rows"]), 1)

    def test_synthetic_pose_fixtures_and_assets_present(self):
        assets_dir = os.path.join(ASD_ROOT, "assets")
        self.assertTrue(os.path.isfile(os.path.join(assets_dir, "pose_landmarker_full.task")))
        self.assertTrue(os.path.isfile(os.path.join(assets_dir, "efficientdet_lite0.tflite")))

        with IsolatedRuntime():
            up = make_pose(100.0, posture="upright")
            self.assertEqual(up.posture, "upright")
            self.assertTrue(up.is_detected)

            fall_seq = build_fall_sequence(start_ts=1000.0)
            self.assertGreaterEqual(len(fall_seq), 15)
            self.assertEqual(fall_seq[0].posture, "upright")
            self.assertEqual(fall_seq[-1].posture, "lying")

            imm_seq = build_immobility_sequence(start_ts=2000.0, duration=16.0)
            self.assertGreaterEqual(len(imm_seq), 30)
            self.assertTrue(all(p.posture == "lying" for p in imm_seq))

    def test_json_report_schema_helper(self):
        rep = build_json_report(
            mode="sanity",
            tiers_run=["sanity"],
            records=[{"id": "t1", "status": "passed", "duration_sec": 0.01, "message": ""}],
            duration_sec=0.05,
        )
        encoded = json.dumps(rep)
        decoded = json.loads(encoded)
        for key in ("timestamp_utc", "mode", "tiers_run", "summary", "results"):
            self.assertIn(key, decoded)
        self.assertEqual(decoded["summary"]["total"], 1)
        self.assertEqual(decoded["summary"]["passed"], 1)
        self.assertEqual(decoded["summary"]["failed"], 0)
        self.assertEqual(decoded["summary"]["errors"], 0)
