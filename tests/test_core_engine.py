import math
import os
import smtplib
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

os.environ.setdefault("HEALTHGUARD_SKIP_MODEL_DOWNLOAD", "1")

import alert_manager
import config
import database
from alert_manager import AlertManager
from camera_manager import CameraManager
from environment_analyzer import EnvironmentAnalyzer
from fall_detector import FallDetector
from immobility_detector import ImmobilityDetector
from models import AlertInfo, DetectionEvent, PoseData
from neurological_detector import NeurologicalDetector
from pose_estimator import PoseEstimator
from seizure_detector import SeizureDetector
from stroke_risk_engine import StrokeRiskEngine


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD_DB_PATH = os.path.join(REPO_ROOT, "health_guard.db")
DEMO_FALL_IMG = os.path.join(REPO_ROOT, "report", "images", "demo_fall.jpg")
SAMPLE_FALL_MP4 = os.path.join(REPO_ROOT, "static", "records", "incident_1791804958.mp4")
SIM_FALL_MP4 = os.path.join(REPO_ROOT, "sim_fall.mp4")

_CONFIG_KEYS_TO_SNAPSHOT = (
    "BASE_DIR",
    "DATA_DIR",
    "SETTINGS_FILE",
    "USER_SETTINGS_FILE",
    "CAMERA_SOURCE",
    "CAMERA_FPS",
    "DEMO_MODE",
    "PRIVACY_MODE",
    "SOUND_ALERT_ENABLED",
    "NTFY_TOPIC",
    "PATIENT_NAME",
    "PATIENT_AGE",
    "EMERGENCY_PHONE",
    "RECEIVER_EMAIL",
    "SMTP_USER",
    "SMTP_PASS",
    "EMAIL_FROM",
    "EMAIL_PASSWORD",
    "EMAIL_TO",
    "EMAIL_ENABLED",
    "TELEGRAM_ENABLED",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_IDS",
    "ALERT_COOLDOWN",
    "ALERT_INCLUDE_SNAPSHOT",
    "SAFE_ZONES",
    "SAFE_ZONES_FILE",
    "FURNITURE_DETECTION_ENABLED",
    "FURNITURE_REFRESH_SECONDS",
    "ENVIRONMENT_ANALYSIS_ENABLED",
    "USER_IMMOBILITY_TIMEOUT",
    "IMMOBILITY_SEVERITY_STEPS",
    "IMMOBILITY_TIMEOUT",
    "LYING_ANGLE",
    "FALL_VELOCITY_THRESHOLD",
    "FALL_RECOVERY_TIMEOUT",
    "FALL_GETUP_CONFIRM",
    "IMMOBILITY_MOVEMENT_THRESHOLD",
    "CONFIDENCE_THRESHOLD",
    "RISK_HOLD_SECONDS",
    "CANCEL_GESTURE_SECONDS",
    "AUTO_CANCEL_IF_UPRIGHT_SECONDS",
    "BLACKBOX_MIN_FRAMES",
    "BLACKBOX_MAX_FILES",
)


class ConfigIsolationMixin:
    """Saves/restores mutable config globals and isolates DB/files into a temp directory."""

    def _setup_isolation(self):
        self._orig_config = {k: getattr(config, k) for k in _CONFIG_KEYS_TO_SNAPSHOT}
        self._orig_safe_zones = list(config.SAFE_ZONES)
        self._orig_steps = list(config.IMMOBILITY_SEVERITY_STEPS)
        self._orig_email_to = list(config.EMAIL_TO)
        self._orig_tg_ids = list(config.TELEGRAM_CHAT_IDS)
        self._orig_db_env = os.environ.get("HEALTHGUARD_DB_PATH")
        self._orig_db_path = database.DB_PATH

        self._tmpdir_obj = tempfile.TemporaryDirectory()
        self.tmpdir = self._tmpdir_obj.name
        self.temp_db_path = os.path.join(self.tmpdir, "test_health_guard.db")
        os.environ["HEALTHGUARD_DB_PATH"] = self.temp_db_path
        database.DB_PATH = self.temp_db_path

        config.BASE_DIR = self.tmpdir
        config.DATA_DIR = os.path.join(self.tmpdir, "data")
        config.SETTINGS_FILE = os.path.join(config.DATA_DIR, "settings.json")
        config.USER_SETTINGS_FILE = config.SETTINGS_FILE
        config.SAFE_ZONES = []
        config.SAFE_ZONES_FILE = os.path.join(self.tmpdir, "safe_zones.json")
        config.NTFY_TOPIC = ""
        config.RECEIVER_EMAIL = ""
        config.SMTP_USER = ""
        config.SMTP_PASS = ""
        config.EMAIL_FROM = ""
        config.EMAIL_PASSWORD = ""
        config.EMAIL_TO = []
        config.TELEGRAM_BOT_TOKEN = ""
        config.TELEGRAM_CHAT_IDS = []
        config.SOUND_ALERT_ENABLED = False
        config.PRIVACY_MODE = False
        config.set_demo_mode(False)
        config.apply_immobility_timeout(10.0)

    def _teardown_isolation(self):
        for k, v in self._orig_config.items():
            setattr(config, k, v)
        config.SAFE_ZONES = self._orig_safe_zones
        config.IMMOBILITY_SEVERITY_STEPS = self._orig_steps
        config.EMAIL_TO = self._orig_email_to
        config.TELEGRAM_CHAT_IDS = self._orig_tg_ids

        if self._orig_db_env is None:
            os.environ.pop("HEALTHGUARD_DB_PATH", None)
        else:
            os.environ["HEALTHGUARD_DB_PATH"] = self._orig_db_env
        database.DB_PATH = self._orig_db_path
        self._tmpdir_obj.cleanup()


def make_pose_data(
    posture: str = "upright",
    timestamp: float = 100.0,
    torso_center=(0.5, 0.45),
    body_length: float = 0.5,
    body_angle: float = 85.0,
    height_ratio: float = 0.95,
    bbox_aspect: float = 0.35,
    is_detected: bool = True,
    hands_up: bool = False,
    wrist_dx: float = 0.0,
    wrist_dy: float = 0.0,
    ankle_dy: float = 0.0,
) -> PoseData:
    """Helper building deterministic PoseData fixtures with full landmark visibility."""
    if not is_detected:
        return PoseData(is_detected=False, posture="unknown", timestamp=timestamp, frame_aspect=4.0 / 3.0)

    tx, ty = torso_center
    if posture == "lying":
        nose = (tx - 0.18, ty - 0.02)
        l_sh = (tx - 0.10, ty - 0.02)
        r_sh = (tx - 0.10, ty + 0.02)
        l_hip = (tx + 0.06, ty - 0.02)
        r_hip = (tx + 0.06, ty + 0.02)
        l_knee = (tx + 0.18, ty - 0.02)
        r_knee = (tx + 0.18, ty + 0.02)
        l_ank = (tx + 0.28, ty - 0.02 + ankle_dy)
        r_ank = (tx + 0.28, ty + 0.02 + ankle_dy)
        l_el = (tx - 0.04, ty - 0.05)
        r_el = (tx - 0.04, ty + 0.05)
        l_wr = (tx + 0.02 + wrist_dx, ty - 0.06 + wrist_dy)
        r_wr = (tx + 0.02 + wrist_dx, ty + 0.06 + wrist_dy)
        body_height = 0.12
    elif posture == "sitting":
        nose = (tx, ty - 0.16)
        l_sh = (tx - 0.06, ty - 0.08)
        r_sh = (tx + 0.06, ty - 0.08)
        l_hip = (tx - 0.05, ty + 0.08)
        r_hip = (tx + 0.05, ty + 0.08)
        l_knee = (tx - 0.06, ty + 0.18)
        r_knee = (tx + 0.06, ty + 0.18)
        l_ank = (tx - 0.06, ty + 0.28 + ankle_dy)
        r_ank = (tx + 0.06, ty + 0.28 + ankle_dy)
        l_el = (tx - 0.10, ty)
        r_el = (tx + 0.10, ty)
        if hands_up:
            l_wr = (tx - 0.09, nose[1] - 0.08)
            r_wr = (tx + 0.09, nose[1] - 0.08)
        else:
            l_wr = (tx - 0.10 + wrist_dx, ty + 0.04 + wrist_dy)
            r_wr = (tx + 0.10 + wrist_dx, ty + 0.04 + wrist_dy)
        body_height = 0.34
    else:  # upright
        nose = (tx, ty - 0.22)
        l_sh = (tx - 0.07, ty - 0.12)
        r_sh = (tx + 0.07, ty - 0.12)
        l_hip = (tx - 0.05, ty + 0.08)
        r_hip = (tx + 0.05, ty + 0.08)
        l_knee = (tx - 0.05, ty + 0.22)
        r_knee = (tx + 0.05, ty + 0.22)
        l_ank = (tx - 0.05, ty + 0.36 + ankle_dy)
        r_ank = (tx + 0.05, ty + 0.36 + ankle_dy)
        l_el = (tx - 0.10, ty - 0.02)
        r_el = (tx + 0.10, ty - 0.02)
        if hands_up:
            l_wr = (tx - 0.09, nose[1] - 0.08)
            r_wr = (tx + 0.09, nose[1] - 0.08)
        else:
            l_wr = (tx - 0.11 + wrist_dx, ty + 0.06 + wrist_dy)
            r_wr = (tx + 0.11 + wrist_dx, ty + 0.06 + wrist_dy)
        body_height = 0.48

    vis = {
        "nose": 0.95,
        "left_eye": 0.95,
        "right_eye": 0.95,
        "left_shoulder": 0.95,
        "right_shoulder": 0.95,
        "left_elbow": 0.95,
        "right_elbow": 0.95,
        "left_wrist": 0.95,
        "right_wrist": 0.95,
        "left_hip": 0.95,
        "right_hip": 0.95,
        "left_knee": 0.95,
        "right_knee": 0.95,
        "left_ankle": 0.95,
        "right_ankle": 0.95,
    }
    return PoseData(
        nose=nose,
        left_shoulder=l_sh,
        right_shoulder=r_sh,
        left_elbow=l_el,
        right_elbow=r_el,
        left_wrist=l_wr,
        right_wrist=r_wr,
        left_hip=l_hip,
        right_hip=r_hip,
        left_knee=l_knee,
        right_knee=r_knee,
        left_ankle=l_ank,
        right_ankle=r_ank,
        torso_center=torso_center,
        body_height=body_height,
        body_angle=body_angle,
        bbox_aspect=bbox_aspect,
        body_length=body_length,
        height_ratio=height_ratio,
        posture=posture,
        visibility=vis,
        is_detected=True,
        detection_confidence=0.95,
        timestamp=timestamp,
        frame_aspect=4.0 / 3.0,
    )


class TestPoseEstimator(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        self.estimator = PoseEstimator()

    def tearDown(self):
        self.estimator.close()
        self._teardown_isolation()

    def test_real_fall_image_detection_and_injected_timestamp(self):
        img = cv2.imread(DEMO_FALL_IMG)
        self.assertIsNotNone(img)
        pd = self.estimator.process_frame(img, timestamp=1000.0)
        self.assertTrue(pd.is_detected)
        self.assertEqual(pd.posture, "lying")
        self.assertEqual(pd.timestamp, 1000.0)
        self.assertLess(pd.body_angle, 45.0)

    def test_zero_timestamp_and_reset_monotonicity(self):
        img = cv2.imread(DEMO_FALL_IMG)
        self.assertIsNotNone(img)
        pd1 = self.estimator.process_frame(img, timestamp=0.0)
        pd2 = self.estimator.process_frame(img, timestamp=0.0)
        self.estimator.reset()
        pd3 = self.estimator.process_frame(img, timestamp=0.0)
        self.assertEqual(pd1.timestamp, 0.0)
        self.assertEqual(pd2.timestamp, 0.0)
        self.assertEqual(pd3.timestamp, 0.0)
        self.assertTrue(pd3.is_detected)

    def test_sample_video_timestamps_and_detection(self):
        cap = cv2.VideoCapture(SAMPLE_FALL_MP4)
        self.assertTrue(cap.isOpened())
        try:
            detected_count = 0
            for i in range(8):
                ok, frame = cap.read()
                self.assertTrue(ok)
                ts = 2000.0 + i * 0.1
                pd = self.estimator.process_frame(frame, timestamp=ts)
                self.assertAlmostEqual(pd.timestamp, ts, places=6)
                if pd.is_detected:
                    detected_count += 1
            self.assertGreaterEqual(detected_count, 5)
        finally:
            cap.release()

    def test_blank_frame_returns_undetected_and_resets(self):
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        pd1 = self.estimator.process_frame(blank, timestamp=3000.0)
        pd2 = self.estimator.process_frame(blank, timestamp=3002.0)
        self.assertFalse(pd1.is_detected)
        self.assertEqual(pd1.posture, "unknown")
        self.assertFalse(pd2.is_detected)
        self.assertEqual(pd2.posture, "unknown")

    def test_classify_posture_upright_sitting_lying(self):
        upright = make_pose_data(posture="upright", body_angle=85.0, height_ratio=0.95, bbox_aspect=0.3)
        sitting = make_pose_data(posture="sitting", body_angle=75.0, height_ratio=0.68, bbox_aspect=0.5)
        lying = make_pose_data(posture="lying", body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        self.assertEqual(PoseEstimator.classify_posture(upright), "upright")
        self.assertEqual(PoseEstimator.classify_posture(sitting), "sitting")
        self.assertEqual(PoseEstimator.classify_posture(lying), "lying")

    def test_close_is_idempotent_and_safe(self):
        self.estimator.close()
        self.estimator.close()
        blank = np.zeros((240, 320, 3), dtype=np.uint8)
        pd = self.estimator.process_frame(blank, timestamp=5.0)
        self.assertFalse(pd.is_detected)
        self.assertEqual(pd.timestamp, 5.0)

    def test_concurrent_process_frame_and_close(self):
        img = cv2.imread(DEMO_FALL_IMG)
        self.assertIsNotNone(img)
        for trial in range(5):
            est = self.estimator if trial == 0 else PoseEstimator()
            errors = []
            started = threading.Event()
            stop_flag = threading.Event()

            def worker():
                try:
                    ts = 100.0 + trial * 10.0
                    while not stop_flag.is_set():
                        pd = est.process_frame(img, timestamp=ts)
                        self.assertIsInstance(pd, PoseData)
                        started.set()
                        ts += 0.03
                except Exception as exc:
                    errors.append(exc)
                    started.set()

            t = threading.Thread(target=worker)
            t.start()
            self.assertTrue(started.wait(timeout=5.0))
            time.sleep(0.02)
            est.close()
            stop_flag.set()
            t.join(timeout=5.0)
            self.assertFalse(t.is_alive())
            self.assertEqual(errors, [])
            post_pd = est.process_frame(img, timestamp=999.0)
            self.assertFalse(post_pd.is_detected)
            self.assertEqual(post_pd.posture, "unknown")


class TestFallDetector(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        self.detector = FallDetector()

    def tearDown(self):
        self._teardown_isolation()

    def test_fsm_standing_falling_on_floor_confirmed_fall(self):
        # Upright history
        for t, y in ((100.0, 0.35), (100.1, 0.35), (100.2, 0.35)):
            ev = self.detector.update(
                make_pose_data("upright", timestamp=t, torso_center=(0.5, y), body_angle=85.0, height_ratio=0.92)
            )
            self.assertIsNone(ev)
        self.assertEqual(self.detector.state, "STANDING")

        # Rapid downward drop -> FALLING
        ev = self.detector.update(
            make_pose_data("sitting", timestamp=100.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.assertIsNone(ev)
        self.assertEqual(self.detector.state, "FALLING")

        # Lying on floor -> ON_FLOOR
        ev = self.detector.update(
            make_pose_data("lying", timestamp=100.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        self.assertIsNone(ev)
        self.assertEqual(self.detector.state, "ON_FLOOR")

        # Sustained lying past FALL_RECOVERY_TIMEOUT (3.0s) -> CONFIRMED_FALL
        ev = self.detector.update(
            make_pose_data("lying", timestamp=103.7, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        self.assertIsNotNone(ev)
        self.assertEqual(self.detector.state, "CONFIRMED_FALL")
        self.assertEqual(ev.event_type, "fall")
        self.assertEqual(ev.severity, "critical")

    def test_zero_timestamp_start_fall_progression(self):
        for t in (0.0, 0.1, 0.2):
            self.detector.update(
                make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35), body_angle=85.0, height_ratio=0.92),
                timestamp=t,
            )
        self.detector.update(
            make_pose_data("sitting", timestamp=0.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60),
            timestamp=0.45,
        )
        self.assertEqual(self.detector.state, "FALLING")
        self.detector.update(
            make_pose_data("lying", timestamp=0.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8),
            timestamp=0.6,
        )
        self.assertEqual(self.detector.state, "ON_FLOOR")
        ev = self.detector.update(
            make_pose_data("lying", timestamp=3.7, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8),
            timestamp=3.7,
        )
        self.assertIsNotNone(ev)
        self.assertEqual(ev.timestamp, 3.7)
        self.assertEqual(self.detector.state, "CONFIRMED_FALL")

    def test_standalone_pose_data_zero_and_unset_timestamps(self):
        # Explicit pose_data.timestamp=0.0 without timestamp= kwarg must use 0.0, not time.time()
        for t in (0.0, 0.1, 0.2):
            self.detector.update(
                make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35), body_angle=85.0, height_ratio=0.92)
            )
        self.assertEqual(self.detector.history[0][0], 0.0)
        self.detector.update(
            make_pose_data("sitting", timestamp=0.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.assertEqual(self.detector.state, "FALLING")
        self.detector.update(
            make_pose_data("lying", timestamp=0.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        ev = self.detector.update(
            make_pose_data("lying", timestamp=3.7, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        self.assertIsNotNone(ev)
        self.assertEqual(ev.timestamp, 3.7)

        # Default PoseData() with unset timestamp=None falls back to time.time()
        self.detector.reset()
        before = time.time()
        self.detector.update(PoseData(is_detected=True, posture="upright", body_length=0.5, height_ratio=0.95))
        after = time.time()
        self.assertIsNotNone(self.detector.last_seen_time)
        self.assertGreaterEqual(self.detector.last_seen_time, before - 0.05)
        self.assertLessEqual(self.detector.last_seen_time, after + 0.05)

    def test_recovery_from_on_floor_returns_to_standing(self):
        for t in (10.0, 10.1, 10.2):
            self.detector.update(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self.detector.update(
            make_pose_data("sitting", timestamp=10.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.detector.update(
            make_pose_data("lying", timestamp=10.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        self.assertEqual(self.detector.state, "ON_FLOOR")

        # Gets back up for >= FALL_GETUP_CONFIRM (1.0s)
        self.assertIsNone(self.detector.update(make_pose_data("upright", timestamp=11.0, torso_center=(0.5, 0.40))))
        self.assertIsNone(self.detector.update(make_pose_data("upright", timestamp=12.1, torso_center=(0.5, 0.38))))
        self.assertEqual(self.detector.state, "STANDING")

    def test_falling_timeout_without_lying_cancels(self):
        for t in (20.0, 20.1, 20.2):
            self.detector.update(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self.detector.update(
            make_pose_data("sitting", timestamp=20.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.assertEqual(self.detector.state, "FALLING")

        # Holds sitting past FALL_DETECTION_WINDOW (2.0s)
        ev = self.detector.update(
            make_pose_data("sitting", timestamp=22.6, torso_center=(0.5, 0.65), body_angle=75.0, height_ratio=0.70)
        )
        self.assertIsNone(ev)
        self.assertEqual(self.detector.state, "STANDING")

    def test_lost_person_timeout_confirms_fall(self):
        # Case 1: ON_FLOOR then lost
        for t in (30.0, 30.1, 30.2):
            self.detector.update(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self.detector.update(
            make_pose_data("sitting", timestamp=30.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.detector.update(
            make_pose_data("lying", timestamp=30.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        )
        ev = self.detector.update(make_pose_data(is_detected=False, timestamp=30.6 + config.FALL_LOST_TIMEOUT))
        self.assertIsNotNone(ev)
        self.assertEqual(self.detector.state, "CONFIRMED_FALL")
        self.assertEqual(ev.event_type, "fall")
        self.assertEqual(ev.severity, "critical")

        # Case 2: FALLING inside center frame then lost
        self.detector.reset()
        for t in (40.0, 40.1, 40.2):
            self.detector.update(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self.detector.update(
            make_pose_data("sitting", timestamp=40.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60)
        )
        self.assertEqual(self.detector.state, "FALLING")
        ev2 = self.detector.update(make_pose_data(is_detected=False, timestamp=40.45 + config.FALL_LOST_TIMEOUT))
        self.assertIsNotNone(ev2)
        self.assertEqual(self.detector.state, "CONFIRMED_FALL")
        self.assertEqual(ev2.severity, "critical")


class TestImmobilityDetector(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        self.detector = ImmobilityDetector()

    def tearDown(self):
        self._teardown_isolation()

    def test_severity_escalation_four_steps_with_injected_timestamps(self):
        for base in (0.0, 200.0):
            self.detector.reset()
            self.assertIsNone(self.detector.update(make_pose_data("lying", timestamp=base), timestamp=base))
            self.assertIsNone(self.detector.update(make_pose_data("lying", timestamp=base + 2.5), timestamp=base + 2.5))

            ev_low = self.detector.update(make_pose_data("lying", timestamp=base + 3.1), timestamp=base + 3.1)
            self.assertIsNotNone(ev_low)
            self.assertEqual(ev_low.severity, "low")

            ev_med = self.detector.update(make_pose_data("lying", timestamp=base + 6.1), timestamp=base + 6.1)
            self.assertIsNotNone(ev_med)
            self.assertEqual(ev_med.severity, "medium")

            ev_high = self.detector.update(make_pose_data("lying", timestamp=base + 10.1), timestamp=base + 10.1)
            self.assertIsNotNone(ev_high)
            self.assertEqual(ev_high.severity, "high")

            ev_crit = self.detector.update(make_pose_data("lying", timestamp=base + 15.1), timestamp=base + 15.1)
            self.assertIsNotNone(ev_crit)
            self.assertEqual(ev_crit.severity, "critical")

    def test_anchor_displacement_resets_timer(self):
        self.assertIsNone(self.detector.update(make_pose_data("lying", timestamp=200.0)))
        ev_low = self.detector.update(make_pose_data("lying", timestamp=203.1))
        self.assertEqual(ev_low.severity, "low")

        # Shift torso & keypoints >= 0.08 * L (L=0.5 -> shift >= 0.04; shift 0.12)
        moved = make_pose_data("lying", timestamp=204.0, torso_center=(0.62, 0.55))
        self.assertIsNone(self.detector.update(moved))

        # 2.0s after movement -> still below 3.0s
        still_2s = make_pose_data("lying", timestamp=206.0, torso_center=(0.62, 0.55))
        self.assertIsNone(self.detector.update(still_2s))

        # 3.1s after movement -> low again
        still_3s = make_pose_data("lying", timestamp=207.1, torso_center=(0.62, 0.55))
        ev_again = self.detector.update(still_3s)
        self.assertIsNotNone(ev_again)
        self.assertEqual(ev_again.severity, "low")

    def test_standalone_pose_data_zero_and_unset_timestamps(self):
        # Explicit pose_data.timestamp=0.0 without timestamp= kwarg must progress cleanly from 0.0
        self.assertIsNone(self.detector.update(make_pose_data("lying", timestamp=0.0)))
        self.assertEqual(self.detector.immobility_start_time, 0.0)
        ev_low = self.detector.update(make_pose_data("lying", timestamp=3.5))
        self.assertIsNotNone(ev_low)
        self.assertEqual(ev_low.severity, "low")
        self.assertEqual(ev_low.timestamp, 3.5)

        # Default PoseData() with unset timestamp=None falls back to time.time()
        self.detector.reset()
        before = time.time()
        self.detector.update(PoseData(is_detected=True, posture="lying", body_length=0.5, height_ratio=0.25))
        after = time.time()
        self.assertIsNotNone(self.detector.immobility_start_time)
        self.assertGreaterEqual(self.detector.immobility_start_time, before - 0.05)
        self.assertLessEqual(self.detector.immobility_start_time, after + 0.05)


class TestEnvironmentAnalyzer(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        config.FURNITURE_DETECTION_ENABLED = False
        self.analyzer = EnvironmentAnalyzer()

    def tearDown(self):
        self.analyzer.close()
        self._teardown_isolation()

    def test_safe_zones_temp_json_persistence_and_containment(self):
        zones = [{"x1": 0.1, "y1": 0.5, "x2": 0.5, "y2": 0.9, "label": "bed"}]
        self.analyzer.set_safe_zones(zones)
        self.assertTrue(os.path.exists(config.SAFE_ZONES_FILE))

        # Reset in-memory SAFE_ZONES to force reload from temp JSON
        config.SAFE_ZONES = []
        reloaded = EnvironmentAnalyzer()
        try:
            self.assertEqual(reloaded.safe_zones, zones)

            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            pose_inside = make_pose_data("lying", timestamp=10.0, torso_center=(0.25, 0.70))
            res_in = reloaded.analyze(frame, pose_inside, timestamp=10.0)
            self.assertTrue(res_in["is_in_safe_zone"])
            self.assertTrue(res_in["suppress_alert"])

            pose_outside = make_pose_data("lying", timestamp=10.5, torso_center=(0.80, 0.70))
            res_out = reloaded.analyze(frame, pose_outside, timestamp=10.5)
            self.assertFalse(res_out["is_in_safe_zone"])
            self.assertFalse(res_out["suppress_alert"])
        finally:
            reloaded.close()

    def test_close_is_idempotent(self):
        self.analyzer.close()
        self.analyzer.close()

    def test_concurrent_analyze_and_close_with_detector(self):
        img = cv2.imread(DEMO_FALL_IMG)
        self.assertIsNotNone(img)
        pose = make_pose_data("lying", timestamp=10.0)
        config.FURNITURE_DETECTION_ENABLED = True
        config.FURNITURE_REFRESH_SECONDS = 0.0
        for trial in range(5):
            ea = EnvironmentAnalyzer()
            errors = []
            stop_flag = threading.Event()
            started = threading.Event()
            close_barrier = threading.Barrier(2)

            def analyzer_worker(offset):
                try:
                    ts = 100.0 + trial * 10.0 + offset
                    while not stop_flag.is_set():
                        res = ea.analyze(img, pose, timestamp=ts)
                        self.assertIn("suppress_alert", res)
                        started.set()
                        ts += 0.05
                except Exception as exc:
                    errors.append(exc)
                    started.set()

            def closer_worker():
                try:
                    close_barrier.wait(timeout=5.0)
                    ea.close()
                except Exception as exc:
                    errors.append(exc)

            w1 = threading.Thread(target=analyzer_worker, args=(0.0,))
            w2 = threading.Thread(target=analyzer_worker, args=(0.02,))
            w1.start()
            w2.start()
            self.assertTrue(started.wait(timeout=5.0))
            time.sleep(0.01)

            c1 = threading.Thread(target=closer_worker)
            c2 = threading.Thread(target=closer_worker)
            c1.start()
            c2.start()
            c1.join(timeout=6.0)
            c2.join(timeout=6.0)
            stop_flag.set()
            w1.join(timeout=5.0)
            w2.join(timeout=5.0)

            self.assertFalse(c1.is_alive() or c2.is_alive() or w1.is_alive() or w2.is_alive())
            self.assertEqual(errors, [])
            self.assertTrue(ea._closed)
            self.assertIsNone(ea.detector)
            self.assertIsNone(ea._bg_thread)
            post = ea.analyze(img, pose, timestamp=999.0)
            self.assertFalse(post["suppress_alert"])


class TestStrokeRiskEngine(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        config.FURNITURE_DETECTION_ENABLED = False
        self.engine = StrokeRiskEngine()
        self.engine.pose_estimator.draw_landmarks = lambda frm, pd: frm

    def tearDown(self):
        self.engine.shutdown()
        self._teardown_isolation()

    def _run_pose(self, pose: PoseData, frame: np.ndarray = None) -> dict:
        if frame is None:
            frame = np.zeros((240, 320, 3), dtype=np.uint8)
        self.engine.pose_estimator.process_frame = lambda frm, timestamp=None: pose
        return self.engine.process_frame(frame, timestamp=pose.timestamp)

    def test_process_frame_returns_dict_and_non_negative_uptime_at_zero_timestamp(self):
        res0 = self._run_pose(make_pose_data("upright", timestamp=0.0))
        self.assertIsInstance(res0, dict)
        self.assertGreaterEqual(res0["status"].uptime_seconds, 0.0)
        self.assertIsNotNone(self.engine.latest_frame)

        res1 = self._run_pose(make_pose_data("upright", timestamp=0.5))
        self.assertAlmostEqual(res1["status"].uptime_seconds, 0.5, places=6)
        self.assertAlmostEqual(res1["status"].fps, 2.0, places=1)

    def test_post_fall_escalation(self):
        # Trigger a fall from t=100.0 to t=103.8
        for t in (100.0, 100.1, 100.2):
            self._run_pose(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self._run_pose(make_pose_data("sitting", timestamp=100.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60))
        self._run_pose(make_pose_data("lying", timestamp=100.6, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        fall_res = self._run_pose(make_pose_data("lying", timestamp=103.8, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        self.assertEqual(fall_res["risk_level"], "critical")

        # Recover briefly so immobility timer restarts cleanly, or stay lying -> wait for immobility escalation
        # Here immobility started at 100.6; at 103.8 duration is 3.2s -> 'low' immobility emitted and escalated by +1 to 'medium'!
        # Let's check events at 103.8 or 106.7 (where 'medium' immobility escalates to 'high')
        imm_res = self._run_pose(make_pose_data("lying", timestamp=106.7, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        imm_events = [e for e in imm_res["events"] if e.event_type == "immobility"]
        self.assertTrue(imm_events)
        self.assertEqual(imm_events[0].severity, "high")
        self.assertIn("Nguy cơ Đột Quỵ Cao", imm_events[0].description)

    def test_cancel_gesture_clears_active_risk(self):
        # Hold high risk via immobility at t=110.1
        self._run_pose(make_pose_data("lying", timestamp=100.0, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        res_high = self._run_pose(make_pose_data("lying", timestamp=110.1, torso_center=(0.5, 0.80), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        self.assertEqual(res_high["risk_level"], "high")

        # Sitting with both wrists above nose for >= CANCEL_GESTURE_SECONDS (2.0s)
        self._run_pose(make_pose_data("sitting", timestamp=111.0, hands_up=True))
        res_cancel = self._run_pose(make_pose_data("sitting", timestamp=113.1, hands_up=True))
        self.assertEqual(res_cancel["risk_level"], "normal")
        self.assertEqual(res_cancel["events"], [])

    def test_safe_zone_suppresses_fall_and_immobility_alerts(self):
        self.engine.environment_analyzer.set_safe_zones(
            [{"x1": 0.2, "y1": 0.5, "x2": 0.8, "y2": 0.95, "label": "bed"}]
        )
        for t in (100.0, 100.1, 100.2):
            self._run_pose(make_pose_data("upright", timestamp=t, torso_center=(0.5, 0.35)))
        self._run_pose(make_pose_data("sitting", timestamp=100.45, torso_center=(0.5, 0.65), body_angle=50.0, height_ratio=0.60))
        self._run_pose(make_pose_data("lying", timestamp=100.6, torso_center=(0.5, 0.75), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        res = self._run_pose(make_pose_data("lying", timestamp=104.0, torso_center=(0.5, 0.75), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8))
        self.assertEqual(res["risk_level"], "normal")
        self.assertFalse(res["alert_sent"])

    def test_blackbox_recording_produces_valid_nonempty_mp4_and_skips_short_buffer(self):
        records_dir = os.path.join(config.BASE_DIR, "static", "records")
        # 1. Trigger demo event with only 1 frame (< BLACKBOX_MIN_FRAMES=5) -> no MP4 emitted
        self.engine.trigger_demo_event("fall", timestamp=200.0)
        self._run_pose(make_pose_data("lying", timestamp=200.0))
        time.sleep(0.2)
        self.assertEqual([f for f in os.listdir(records_dir) if f.endswith(".mp4")], [])

        # Reset and populate 11 frames at 10 FPS (dt = 1.0s over 11 frames)
        self.engine.reset()
        frame = np.full((240, 320, 3), 128, dtype=np.uint8)
        for i in range(10):
            self._run_pose(make_pose_data("upright", timestamp=300.0 + i * 0.1), frame=frame)
        self.engine.trigger_demo_event("fall", timestamp=301.0)
        self._run_pose(make_pose_data("lying", timestamp=301.0), frame=frame)

        # Shutdown joins blackbox writer thread deterministically
        self.engine.shutdown()

        mp4s = [f for f in os.listdir(records_dir) if f.endswith(".mp4") and not f.startswith(".tmp_")]
        tmps = [f for f in os.listdir(records_dir) if f.startswith(".tmp_")]
        self.assertEqual(tmps, [])
        self.assertEqual(len(mp4s), 1)
        mp4_path = os.path.join(records_dir, mp4s[0])
        self.assertGreater(os.path.getsize(mp4_path), 1000)

        cap = cv2.VideoCapture(mp4_path)
        try:
            self.assertTrue(cap.isOpened())
            fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = float(cap.get(cv2.CAP_PROP_FPS))
            self.assertGreaterEqual(fc, 10)
            self.assertLessEqual(abs(fps - 10.0), 1.5)
            ok, read_frm = cap.read()
            self.assertTrue(ok)
            self.assertIsNotNone(read_frm)
        finally:
            cap.release()

    def test_shutdown_idempotent(self):
        self.engine.shutdown()
        self.engine.shutdown()
        self.assertFalse(self.engine.status.is_running)

    def test_concurrent_process_frame_and_shutdown_no_crash(self):
        fall_img = cv2.imread(DEMO_FALL_IMG)
        self.assertIsNotNone(fall_img)
        for trial in range(5):
            eng = StrokeRiskEngine()
            try:
                errors = []
                first_done = threading.Event()
                stop_flag = threading.Event()

                def worker():
                    try:
                        ts = 100.0 + trial * 10.0
                        while not stop_flag.is_set():
                            res = eng.process_frame(fall_img, timestamp=ts)
                            self.assertIsInstance(res, dict)
                            first_done.set()
                            ts += 0.03
                    except Exception as exc:
                        errors.append(exc)
                        first_done.set()

                t = threading.Thread(target=worker)
                t.start()
                self.assertTrue(first_done.wait(timeout=5.0))
                time.sleep(0.02)
                eng.shutdown()
                stop_flag.set()
                t.join(timeout=5.0)

                self.assertFalse(t.is_alive())
                self.assertEqual(errors, [])
                self.assertTrue(eng._shutting_down)
                self.assertFalse(eng.status.is_running)
                post = eng.process_frame(fall_img, timestamp=999.0)
                self.assertEqual(post["risk_level"], "normal")
                self.assertFalse(post["pose_data"].is_detected)
                self.assertEqual(post["events"], [])
            finally:
                eng.shutdown()

    def test_concurrent_shutdown_waits_for_blackbox_and_reentrant_safe(self):
        records_dir = os.path.join(config.BASE_DIR, "static", "records")
        frame = np.full((240, 320, 3), 128, dtype=np.uint8)
        for i in range(10):
            self._run_pose(make_pose_data("upright", timestamp=500.0 + i * 0.1), frame=frame)
        self.engine.trigger_demo_event("fall", timestamp=501.0)
        self._run_pose(make_pose_data("lying", timestamp=501.0), frame=frame)

        barrier = threading.Barrier(2)
        observations = []
        errors = []

        def caller():
            try:
                barrier.wait(timeout=5.0)
                self.engine.shutdown()
                tmps = [f for f in os.listdir(records_dir) if f.startswith(".tmp_")]
                mp4s = [f for f in os.listdir(records_dir) if f.endswith(".mp4") and not f.startswith(".tmp_")]
                observations.append((
                    list(tmps),
                    list(mp4s),
                    len(self.engine._blackbox_threads),
                    self.engine.pose_estimator.detector is None,
                    self.engine.environment_analyzer.detector is None,
                ))
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=caller)
        t2 = threading.Thread(target=caller)
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)

        self.assertFalse(t1.is_alive() or t2.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(observations), 2)
        for tmps, mp4s, active_bb, pose_closed, env_closed in observations:
            self.assertEqual(tmps, [])
            self.assertIn("incident_501.mp4", mp4s)
            self.assertEqual(active_bb, 0)
            self.assertTrue(pose_closed)
            self.assertTrue(env_closed)

        # Verify re-entrant shutdown() inside pose_estimator.close() does not deadlock
        eng2 = StrokeRiskEngine()
        orig_close = eng2.pose_estimator.close

        def reentrant_close():
            eng2.shutdown()
            orig_close()

        eng2.pose_estimator.close = reentrant_close
        eng2.shutdown()
        self.assertTrue(eng2._shutdown_done.is_set())
        self.assertIsNone(eng2.pose_estimator.detector)


class TestNeurologicalAndSeizureDetectors(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()

    def tearDown(self):
        self._teardown_isolation()

    def test_neurological_detector_seizure_and_tia_and_walking_filter(self):
        nd = NeurologicalDetector()
        # 1. Lying oscillating wrists & ankles (~4 Hz over 3s at 30 Hz) -> seizure
        seizure_events = []
        for i in range(90):
            t = 100.0 + i / 30.0
            osc = 0.08 * math.sin(2 * math.pi * 4.0 * (i / 30.0))
            pd = make_pose_data(
                "lying",
                timestamp=t,
                torso_center=(0.5, 0.75),
                body_angle=15.0,
                height_ratio=0.25,
                bbox_aspect=1.8,
                wrist_dy=osc,
                ankle_dy=osc,
            )
            ev = nd.update(pd, timestamp=t)
            if ev is not None:
                seizure_events.append(ev)
        self.assertTrue(any(e.event_type == "seizure" for e in seizure_events))

        # 2. Sitting fine wrist tremor -> tia_ataxia
        nd.reset()
        tia_events = []
        for i in range(90):
            t = 200.0 + i / 30.0
            tremor = 0.02 * math.sin(2 * math.pi * 4.5 * (i / 30.0))
            pd = make_pose_data(
                "sitting",
                timestamp=t,
                torso_center=(0.5, 0.5),
                body_angle=80.0,
                height_ratio=0.72,
                bbox_aspect=0.5,
                wrist_dy=tremor,
            )
            ev = nd.update(pd, timestamp=t)
            if ev is not None:
                tia_events.append(ev)
        self.assertTrue(any(e.event_type == "tia_ataxia" for e in tia_events))

        # 3. Large torso shift (walking) -> None
        nd.reset()
        walking_events = []
        for i in range(45):
            t = 300.0 + i / 15.0
            osc = 0.08 * math.sin(2 * math.pi * 4.0 * (i / 15.0))
            pd = make_pose_data(
                "lying",
                timestamp=t,
                torso_center=(0.2 + 0.015 * i, 0.75),
                body_angle=15.0,
                height_ratio=0.25,
                bbox_aspect=1.8,
                wrist_dy=osc,
                ankle_dy=osc,
            )
            ev = nd.update(pd, timestamp=t)
            if ev is not None:
                walking_events.append(ev)
        self.assertEqual(walking_events, [])

    def test_seizure_detector_import_and_execution(self):
        for name in (
            "SEIZURE_WINDOW_SECONDS",
            "SEIZURE_FREQUENCY_MIN",
            "SEIZURE_HYSTERESIS",
            "SEIZURE_MIN_BODY_PARTS",
            "SEIZURE_MIN_DURATION",
            "SEIZURE_MAX_TORSO_SHIFT",
            "SEIZURE_REQUIRE_LOW_POSTURE",
            "SEIZURE_MIN_FPS",
            "SEIZURE_REPEAT_INTERVAL",
        ):
            self.assertTrue(hasattr(config, name), f"Missing config.{name}")

        sd = SeizureDetector()
        seizure_events = []
        for i in range(60):
            t = 10.0 + i / 20.0
            osc = 0.08 * math.sin(2 * math.pi * 4.0 * (i / 20.0))
            pd = make_pose_data(
                "lying",
                timestamp=t,
                torso_center=(0.5, 0.75),
                body_angle=15.0,
                height_ratio=0.25,
                bbox_aspect=1.8,
                wrist_dy=osc,
                ankle_dy=osc,
            )
            ev = sd.update(pd, timestamp=t)
            if ev is not None:
                seizure_events.append(ev)
        self.assertTrue(any(e.event_type == "seizure" for e in seizure_events))

        # Upright pose returns None
        self.assertIsNone(sd.update(make_pose_data("upright", timestamp=20.0), timestamp=20.0))

    def test_standalone_pose_data_zero_and_unset_timestamps(self):
        nd = NeurologicalDetector()
        sd = SeizureDetector()

        # Explicit timestamp=0.0 on PoseData without timestamp= kwarg
        p0 = make_pose_data("lying", timestamp=0.0, torso_center=(0.5, 0.75), body_angle=15.0, height_ratio=0.25, bbox_aspect=1.8)
        nd.update(p0)
        sd.update(p0)
        self.assertEqual(nd.torso_history[0][0], 0.0)
        self.assertEqual(sd.history["head"][0][0], 0.0)

        # Progress from t=0.0 without passing timestamp= kwarg
        nd_events = []
        sd_events = []
        for i in range(1, 90):
            t = i / 30.0
            osc = 0.08 * math.sin(2 * math.pi * 4.0 * t)
            pd = make_pose_data(
                "lying",
                timestamp=t,
                torso_center=(0.5, 0.75),
                body_angle=15.0,
                height_ratio=0.25,
                bbox_aspect=1.8,
                wrist_dy=osc,
                ankle_dy=osc,
            )
            ev_nd = nd.update(pd)
            if ev_nd is not None:
                nd_events.append(ev_nd)
            ev_sd = sd.update(pd)
            if ev_sd is not None:
                sd_events.append(ev_sd)
        self.assertTrue(any(e.event_type == "seizure" for e in nd_events))
        self.assertTrue(any(e.event_type == "seizure" for e in sd_events))

        # Unset PoseData().timestamp (None) falls back to time.time() in both detectors
        nd.reset()
        sd.reset()
        unset_pd = PoseData(is_detected=True, posture="lying", body_length=0.5, body_angle=15.0, bbox_aspect=1.8, height_ratio=0.25)
        before = time.time()
        nd.update(unset_pd)
        sd.update(unset_pd)
        after = time.time()
        self.assertGreaterEqual(nd.torso_history[0][0], before - 0.05)
        self.assertLessEqual(nd.torso_history[0][0], after + 0.05)
        self.assertGreaterEqual(sd.history["head"][0][0], before - 0.05)
        self.assertLessEqual(sd.history["head"][0][0], after + 0.05)


class TestConfigSettings(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()

    def tearDown(self):
        self._teardown_isolation()

    def test_load_and_save_settings_temp_path(self):
        tmp_settings = os.path.join(self.tmpdir, "settings.json")
        saved = config.save_settings(
            {
                "camera_source": "sim_fall.mp4",
                "patient_name": "Nguyen Van A",
                "patient_age": "72",
                "emergency_phone": "0901234567",
                "receiver_email": "family@example.com",
                "smtp_user": "bot@example.com",
                "smtp_pass": "secret",
                "ntfy_topic": "custom_topic",
                "immobility_timeout": 25.0,
                "privacy_mode": "false",
                "demo_mode": True,
                "sound_enabled": "0",
            },
            path=tmp_settings,
        )
        self.assertTrue(os.path.exists(tmp_settings))
        self.assertEqual(saved["camera_source"], "sim_fall.mp4")
        self.assertIs(saved["privacy_mode"], False)
        self.assertIs(saved["demo_mode"], True)
        self.assertIs(saved["sound_enabled"], False)
        self.assertEqual(saved["immobility_timeout"], 25.0)

        # Reset globals then reload from temp file
        config.set_demo_mode(False)
        config.PATIENT_NAME = ""
        loaded = config.load_settings(path=tmp_settings)
        self.assertEqual(loaded, saved)
        self.assertEqual(config.PATIENT_NAME, "Nguyen Van A")
        self.assertIs(config.DEMO_MODE, True)
        self.assertEqual(config.USER_IMMOBILITY_TIMEOUT, 25.0)

    def test_zero_arg_settings_functions_honor_monkeypatched_paths(self):
        import json

        prod_settings = os.path.join(REPO_ROOT, "data", "settings.json")
        prod_before = os.stat(prod_settings) if os.path.exists(prod_settings) else None
        if prod_before:
            with open(prod_settings, "rb") as _pf:
                prod_bytes_before = _pf.read()
        else:
            prod_bytes_before = None

        # 1. Zero-arg save_settings / load_settings / save_user_settings / load_user_settings
        #    honor monkeypatched config.SETTINGS_FILE (even if USER_SETTINGS_FILE differs, as in IsolatedRuntime)
        redirected_settings = os.path.join(self.tmpdir, "redirected", "settings.json")
        redirected_user = os.path.join(self.tmpdir, "redirected", "user_settings.json")
        with patch.object(config, "SETTINGS_FILE", redirected_settings), patch.object(
            config, "USER_SETTINGS_FILE", redirected_user
        ):
            saved = config.save_settings({"patient_name": "ZeroArg One", "demo_mode": True})
            self.assertTrue(os.path.isfile(redirected_settings))
            self.assertFalse(os.path.exists(redirected_user))

            config.PATIENT_NAME = ""
            config.set_demo_mode(False)
            loaded = config.load_settings()
            self.assertEqual(loaded, saved)
            self.assertEqual(config.PATIENT_NAME, "ZeroArg One")
            self.assertIs(config.DEMO_MODE, True)

            saved_user = config.save_user_settings({"patient_name": "ZeroArg Two"})
            self.assertEqual(saved_user["patient_name"], "ZeroArg Two")
            with open(redirected_settings, "r", encoding="utf-8") as f:
                on_disk = json.load(f)
            self.assertEqual(on_disk["patient_name"], "ZeroArg Two")

            config.PATIENT_NAME = ""
            loaded_user = config.load_user_settings()
            self.assertEqual(loaded_user["patient_name"], "ZeroArg Two")

        # 2. If only USER_SETTINGS_FILE is redirected (SETTINGS_FILE left at default),
        #    zero-arg save_user_settings / load_user_settings must use USER_SETTINGS_FILE, not prod settings.json
        alias_only_path = os.path.join(self.tmpdir, "alias_only", "user_settings.json")
        with patch.object(config, "SETTINGS_FILE", config._DEFAULT_SETTINGS_FILE), patch.object(
            config, "USER_SETTINGS_FILE", alias_only_path
        ):
            config.save_user_settings({"patient_name": "AliasOnly"})
            self.assertTrue(os.path.isfile(alias_only_path))
            config.PATIENT_NAME = ""
            reloaded_alias = config.load_user_settings()
            self.assertEqual(reloaded_alias["patient_name"], "AliasOnly")

        if prod_before is not None:
            prod_after = os.stat(prod_settings)
            self.assertEqual((prod_before.st_mtime_ns, prod_before.st_size), (prod_after.st_mtime_ns, prod_after.st_size))
            with open(prod_settings, "rb") as f:
                self.assertEqual(f.read(), prod_bytes_before)
        else:
            self.assertFalse(os.path.exists(prod_settings))

    def test_invalid_immobility_timeout_raises_value_error(self):
        with self.assertRaises(ValueError):
            config.apply_immobility_timeout(float("nan"))
        with self.assertRaises(ValueError):
            config.apply_immobility_timeout(float("inf"))

    def test_camera_manager_missing_file_no_fallback_and_valid_file(self):
        cm_missing = CameraManager(os.path.join(self.tmpdir, "missing_clip.mp4"))
        self.assertFalse(cm_missing.connect(allow_fallback=True))
        cm_missing.release()

        if os.path.exists(SIM_FALL_MP4):
            cm_ok = CameraManager(SIM_FALL_MP4)
            try:
                self.assertTrue(cm_ok.connect(allow_fallback=False))
                ret, frm = cm_ok.read_frame()
                self.assertTrue(ret)
                self.assertIsNotNone(frm)
                info = cm_ok.get_info()
                self.assertEqual(info.get("status"), "connected")
            finally:
                cm_ok.release()


class TestDatabaseIsolationAndQueries(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()

    def tearDown(self):
        self._teardown_isolation()

    def test_production_db_untouched_and_isolated_queries(self):
        before = os.stat(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else None

        explicit_db = os.path.join(self.tmpdir, "explicit.db")
        database.init_db(db_path=explicit_db)
        now = time.time()
        database.log_event("fall", "critical", 0.95, "Today fall", timestamp=now, db_path=explicit_db)
        database.log_event("immobility", "high", 0.88, "3d ago", timestamp=now - 3 * 86400, db_path=explicit_db)
        database.log_event("fall", "low", 0.65, "10d ago", timestamp=now - 10 * 86400, db_path=explicit_db)

        recent = database.get_recent_events(limit=10, db_path=explicit_db)
        self.assertEqual(len(recent), 3)
        self.assertEqual(recent[0]["description"], "Today fall")

        stats = database.get_weekly_stats(db_path=explicit_db)
        total_counted = sum(sum(day_counts.values()) for day_counts in stats.values())
        self.assertEqual(total_counted, 2)

        exported = database.get_all_events_for_export(db_path=explicit_db)
        self.assertEqual(len(exported), 3)
        self.assertEqual(len(exported[0]), 5)
        self.assertGreaterEqual(exported[0][0], exported[1][0])

        # Also test env var path resolution
        database.log_event("immobility", "medium", 0.77, "Env DB event", timestamp=now)
        env_recent = database.get_recent_events(limit=5)
        self.assertEqual(len(env_recent), 1)
        self.assertEqual(env_recent[0]["description"], "Env DB event")

        if before is not None:
            after = os.stat(PROD_DB_PATH)
            self.assertEqual((before.st_mtime_ns, before.st_size), (after.st_mtime_ns, after.st_size))

    def test_negative_and_zero_timestamps_and_empty_db_path_fallback(self):
        # get_db_path("") / whitespace falls back to HEALTHGUARD_DB_PATH / DB_PATH
        self.assertEqual(database.get_db_path(""), self.temp_db_path)
        self.assertEqual(database.get_db_path("   "), self.temp_db_path)

        # Negative and zero timestamps must persist cleanly on Windows without Errno 22
        neg_db = os.path.join(self.tmpdir, "neg_ts.db")
        database.log_event("fall", "critical", 0.9, "neg ts", timestamp=-5.0, db_path=neg_db)
        database.log_event("immobility", "high", 0.85, "zero ts", timestamp=0.0, db_path=neg_db)

        recent = database.get_recent_events(limit=10, db_path=neg_db)
        self.assertEqual(len(recent), 2)
        self.assertEqual([(r["timestamp"], r["description"]) for r in recent], [(0.0, "zero ts"), (-5.0, "neg ts")])

        exported = database.get_all_events_for_export(db_path=neg_db)
        self.assertEqual(len(exported), 2)
        self.assertEqual([row[0] for row in exported], [0.0, -5.0])

        # Weekly stats safely excludes pre-epoch rows
        stats = database.get_weekly_stats(db_path=neg_db)
        self.assertEqual(stats, {})


class TestAlertManager(ConfigIsolationMixin, unittest.TestCase):
    def setUp(self):
        self._setup_isolation()
        self.am = AlertManager()

    def tearDown(self):
        self._teardown_isolation()

    def _make_alert(self, ev_type="fall", severity="critical", with_frame=True) -> AlertInfo:
        ev = DetectionEvent(
            event_type=ev_type,
            confidence=0.92,
            severity=severity,
            timestamp=1000.0,
            description="Test fall incident",
        )
        frm = np.zeros((120, 160, 3), dtype=np.uint8) if with_frame else None
        return AlertInfo(event=ev, frame_snapshot=frm)

    def test_message_formatting_no_literal_backslash_n_or_indent_leak(self):
        config.PATIENT_NAME = "Tran Van B"
        config.PATIENT_AGE = "68"
        config.EMERGENCY_PHONE = "0987654321"

        pinfo = self.am._get_patient_info_str()
        self.assertNotIn("\\n", pinfo)
        self.assertIn("\n", pinfo)

        captured_ntfy = {}
        fake_resp = MagicMock(status_code=200, text="ok")
        with patch("alert_manager.requests.post", side_effect=lambda url, **kw: captured_ntfy.update(kw) or fake_resp):
            self.am._send_ntfy(self._make_alert(), "topic_test")
        ntfy_text = captured_ntfy["data"].decode("utf-8")
        self.assertNotIn("\\n", ntfy_text)

        sent_msgs = []
        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        fake_smtp.send_message.side_effect = lambda msg, **kw: sent_msgs.append(msg)
        with patch("alert_manager.smtplib.SMTP", return_value=fake_smtp):
            self.am._send_email(self._make_alert(with_frame=False), "a@b.com", "pw", ["c@d.com"])
        email_body = sent_msgs[0].get_payload()[0].get_payload(decode=True).decode("utf-8")
        self.assertNotIn("\\n", email_body)
        for line in email_body.splitlines():
            self.assertFalse(line.startswith("    "), f"Unexpected leading indent in line: {line!r}")

    def test_ntfy_mocked_delivery_and_error_safety(self):
        config.NTFY_TOPIC = "healthguard_test_topic"
        done = threading.Event()
        calls = []

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            done.set()
            return MagicMock(status_code=200, text="ok")

        with patch("alert_manager.requests.post", side_effect=fake_post):
            ok = self.am.send_alert(self._make_alert(), current_time=100.0)
            self.assertTrue(ok)
            self.assertTrue(done.wait(timeout=2.0))
        self.assertEqual(calls[0][0], "https://ntfy.sh/healthguard_test_topic")

        # HTTP 500 & RequestException do not crash
        with patch("alert_manager.requests.post", return_value=MagicMock(status_code=500, text="err")):
            self.am._send_ntfy(self._make_alert(), "topic_err")
        with patch("alert_manager.requests.post", side_effect=RuntimeError("network down")):
            self.am._send_ntfy(self._make_alert(), "topic_err")

    def test_smtp_mocked_delivery_with_and_without_snapshot_and_email_fallback(self):
        # Use EMAIL_FROM / EMAIL_PASSWORD / EMAIL_TO fallback
        config.EMAIL_FROM = "sender@example.com"
        config.EMAIL_PASSWORD = "app_password"
        config.EMAIL_TO = ["doc@example.com", "care@example.com"]
        config.ALERT_INCLUDE_SNAPSHOT = True

        done = threading.Event()
        sent_msgs = []
        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp

        def fake_send(msg, **kwargs):
            sent_msgs.append((msg, kwargs))
            done.set()

        fake_smtp.send_message.side_effect = fake_send

        with patch("alert_manager.smtplib.SMTP", return_value=fake_smtp) as smtp_cls:
            ok = self.am.send_alert(self._make_alert(with_frame=True), current_time=100.0)
            self.assertTrue(ok)
            self.assertTrue(done.wait(timeout=2.0))

        smtp_cls.assert_called_once()
        fake_smtp.starttls.assert_called_once()
        fake_smtp.login.assert_called_once_with("sender@example.com", "app_password")
        msg, kw = sent_msgs[0]
        self.assertEqual(kw["to_addrs"], ["doc@example.com", "care@example.com"])
        self.assertEqual(len(msg.get_payload()), 2)  # text + snapshot attachment

        # Now without snapshot when ALERT_INCLUDE_SNAPSHOT=False
        config.ALERT_INCLUDE_SNAPSHOT = False
        sent_msgs.clear()
        with patch("alert_manager.smtplib.SMTP", return_value=fake_smtp):
            self.am._send_email(self._make_alert(with_frame=True), "sender@example.com", "app_password", ["doc@example.com"])
        self.assertEqual(len(sent_msgs[0][0].get_payload()), 1)

    def test_telegram_mocked_and_unconfigured_guard(self):
        # Unconfigured Telegram -> returns False and zero HTTP calls
        with patch("alert_manager.requests.post") as mock_post:
            self.assertFalse(self.am.send_alert(self._make_alert(), current_time=100.0))
            mock_post.assert_not_called()

        # Configured Telegram -> sendPhoto when snapshot present, sendMessage when absent
        config.TELEGRAM_BOT_TOKEN = "123:ABC"
        config.TELEGRAM_CHAT_IDS = ["999"]
        config.ALERT_INCLUDE_SNAPSHOT = True
        done = threading.Event()
        urls = []

        def fake_tg_post(url, **kwargs):
            urls.append(url)
            done.set()
            return MagicMock(status_code=200, text="ok")

        with patch("alert_manager.requests.post", side_effect=fake_tg_post):
            self.assertTrue(self.am.send_alert(self._make_alert(with_frame=True), current_time=200.0))
            self.assertTrue(done.wait(timeout=2.0))
        self.assertIn("/sendPhoto", urls[0])

        urls.clear()
        with patch("alert_manager.requests.post", side_effect=fake_tg_post):
            self.am._send_telegram(self._make_alert(with_frame=False), "123:ABC", ["999"])
        self.assertIn("/sendMessage", urls[0])

    def test_cooldown_and_severity_escalation(self):
        config.NTFY_TOPIC = "topic_cooldown"
        config.ALERT_COOLDOWN = 60

        with patch("alert_manager.requests.post", return_value=MagicMock(status_code=200, text="ok")):
            # First alert at t=0.0 succeeds
            self.assertTrue(self.am.send_alert(self._make_alert("immobility", "medium"), current_time=0.0))
            # Same severity within cooldown -> suppressed
            self.assertFalse(self.am.send_alert(self._make_alert("immobility", "medium"), current_time=10.0))
            # Higher severity within cooldown -> allowed
            self.assertTrue(self.am.send_alert(self._make_alert("immobility", "critical"), current_time=20.0))
            # After cooldown -> allowed
            self.assertTrue(self.am.send_alert(self._make_alert("immobility", "critical"), current_time=81.0))


if __name__ == "__main__":
    unittest.main()
