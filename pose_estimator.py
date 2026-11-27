import cv2
import math
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.components.containers.landmark import NormalizedLandmark
import threading
import time
from typing import Optional, List

from models import PoseData
import config

# Chỉ số landmark MediaPipe Pose (33 điểm)
KEYPOINT_INDEX = {
    'nose': 0, 'left_eye': 2, 'right_eye': 5,
    'left_shoulder': 11, 'right_shoulder': 12,
    'left_elbow': 13, 'right_elbow': 14,
    'left_wrist': 15, 'right_wrist': 16,
    'left_hip': 23, 'right_hip': 24,
    'left_knee': 25, 'right_knee': 26,
    'left_ankle': 27, 'right_ankle': 28,
}

# Tỷ lệ thân (vai→hông) trên toàn bộ L theo nhân trắc học, dùng khi không thấy chân
TORSO_TO_L_RATIO = 0.32


class PoseEstimator:
    """
    Wrapper cho MediaPipe Pose (Tasks API, chế độ VIDEO).
    - Trích xuất landmarks với bộ nhớ ngắn hạn (<= 0.5s) để bắc cầu nhiễu che khuất thoáng qua,
      không đóng băng vĩnh viễn khi bộ phận khuất tầm nhìn.
    - Bù tỷ lệ khung hình (aspect = width / height) khi tính L, góc thân và bbox_aspect.
    """
    def __init__(self):
        base_options = python.BaseOptions(model_asset_path=config.POSE_MODEL_PATH)
        options = vision.PoseLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.VIDEO,
            num_poses=config.MAX_POSES,
            min_pose_detection_confidence=config.MIN_DETECTION_CONFIDENCE,
            min_pose_presence_confidence=config.MIN_TRACKING_CONFIDENCE,
            min_tracking_confidence=config.MIN_TRACKING_CONFIDENCE,
            output_segmentation_masks=False
        )
        self.detector = vision.PoseLandmarker.create_from_options(options)
        self._lock = threading.RLock()
        self._closed = False

        self.last_timestamp_ms = -1           # Timestamp (ms) gửi cho MediaPipe - phải tăng dần
        self.last_visible_xyz = [None] * 33   # Giữ vị trí nhìn thấy gần nhất cho nhiễu ngắn hạn
        self.last_visible_ts: List[Optional[float]] = [None] * 33
        self.last_detected_time: Optional[float] = None
        self.smoothed_L = None                # L đã làm mượt (EMA)
        self.smoothed_landmarks = None

        # Bộ lọc tư thế có độ trễ (hysteresis) chống nhấp nháy
        self.stable_posture = "unknown"
        self.candidate_posture = "unknown"
        self.candidate_since: Optional[float] = None

    def reset(self):
        """Xóa toàn bộ bộ nhớ landmark, EMA và trạng thái tư thế (giữ nguyên last_timestamp_ms)."""
        with self._lock:
            self.last_visible_xyz = [None] * 33
            self.last_visible_ts = [None] * 33
            self.last_detected_time = None
            self.smoothed_L = None
            self.smoothed_landmarks = None
            self.stable_posture = "unknown"
            self.candidate_posture = "unknown"
            self.candidate_since = None

    # ------------------------------------------------------------------ #
    def process_frame(self, frame: np.ndarray, timestamp: Optional[float] = None) -> PoseData:
        """Xử lý một khung hình (BGR) → PoseData."""
        h, w = frame.shape[:2]
        aspect = (w / float(h)) if h > 0 else 1.0
        now = float(timestamp) if timestamp is not None else time.time()

        with self._lock:
            if self._closed or self.detector is None:
                return PoseData(timestamp=now, frame_aspect=aspect, is_detected=False, posture="unknown")

            image_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_rgb)

            timestamp_ms = max(0, int(round(now * 1000)))
            if timestamp_ms <= self.last_timestamp_ms:
                timestamp_ms = self.last_timestamp_ms + 1
            self.last_timestamp_ms = timestamp_ms

            results = self.detector.detect_for_video(mp_image, timestamp_ms)
            pose_data = PoseData(timestamp=now, frame_aspect=aspect)

            if not results.pose_landmarks:
                if self.last_detected_time is not None and (now - self.last_detected_time) > 1.5:
                    self.reset()
                pose_data.is_detected = False
                pose_data.posture = "unknown"
                return pose_data

            self.last_detected_time = now
            pose_data.is_detected = True
            raw_landmarks = results.pose_landmarks[0]
            vis_th = config.MIN_LANDMARK_VISIBILITY

            # Chỉ giữ vị trí cũ tối đa 0.5s để chống nhấp nháy che khuất, tránh đóng băng vĩnh viễn
            landmarks = []
            for i, lm in enumerate(raw_landmarks):
                vis = lm.visibility if lm.visibility is not None else 0.0
                if vis >= vis_th:
                    self.last_visible_xyz[i] = (lm.x, lm.y, lm.z)
                    self.last_visible_ts[i] = now
                    x, y, z = lm.x, lm.y, lm.z
                elif (
                    self.last_visible_xyz[i] is not None
                    and self.last_visible_ts[i] is not None
                    and (now - self.last_visible_ts[i]) <= 0.5
                ):
                    x, y, z = self.last_visible_xyz[i]
                else:
                    x, y, z = lm.x, lm.y, lm.z
                landmarks.append(NormalizedLandmark(x=x, y=y, z=z, visibility=vis, presence=lm.presence))
            pose_data.landmarks = landmarks

            vis_scores = [lm.visibility or 0.0 for lm in landmarks]
            pose_data.detection_confidence = float(np.mean(vis_scores))

            for name, idx in KEYPOINT_INDEX.items():
                setattr(pose_data, name, (landmarks[idx].x, landmarks[idx].y))
                pose_data.visibility[name] = vis_scores[idx]

            self._compute_metrics(pose_data, vis_th, aspect)
            pose_data.posture = self._update_posture(pose_data, now)
            return pose_data

    # ------------------------------------------------------------------ #
    def _compute_metrics(self, p: PoseData, vis_th: float, aspect: float = 1.0):
        def dist(a, b):
            return math.hypot((a[0] - b[0]) * aspect, a[1] - b[1])

        def vis(*names):
            return all(p.visibility.get(n, 0.0) >= vis_th for n in names)

        vis_shoulders = [getattr(p, s) for s in ('left_shoulder', 'right_shoulder') if p.visibility.get(s, 0.0) >= vis_th]
        if vis_shoulders:
            shoulder_c = (
                sum(pt[0] for pt in vis_shoulders) / len(vis_shoulders),
                sum(pt[1] for pt in vis_shoulders) / len(vis_shoulders),
            )
        else:
            shoulder_c = p.shoulder_center

        vis_hips = [getattr(p, h_name) for h_name in ('left_hip', 'right_hip') if p.visibility.get(h_name, 0.0) >= vis_th]
        hips_visible = len(vis_hips) > 0
        if hips_visible:
            hip_c = (
                sum(pt[0] for pt in vis_hips) / len(vis_hips),
                sum(pt[1] for pt in vis_hips) / len(vis_hips),
            )
            p.torso_center = ((shoulder_c[0] + hip_c[0]) / 2, (shoulder_c[1] + hip_c[1]) / 2)
        else:
            hip_c = p.hip_center
            p.torso_center = shoulder_c

        # --- L: chiều dài khung xương 2D chuẩn hóa theo tỷ lệ khung hình thực ---
        torso_len = dist(shoulder_c, hip_c)
        head_len = dist(p.nose, shoulder_c)
        shoulder_w = dist(p.left_shoulder, p.right_shoulder)
        leg_lens = []
        for side in ('left', 'right'):
            hip, knee, ankle = (getattr(p, f'{side}_hip'), getattr(p, f'{side}_knee'),
                                getattr(p, f'{side}_ankle'))
            if vis(f'{side}_hip', f'{side}_knee', f'{side}_ankle'):
                leg_lens.append(dist(hip, knee) + dist(knee, ankle))
        if leg_lens:
            raw_L = head_len + torso_len + max(leg_lens)
        elif hips_visible:
            raw_L = torso_len / TORSO_TO_L_RATIO
        else:
            raw_L = max(shoulder_w * 2.6, head_len * 4.5, 0.45)

        raw_L = max(raw_L, 1e-3)
        if self.smoothed_L is None:
            self.smoothed_L = raw_L
        else:
            self.smoothed_L += 0.2 * (raw_L - self.smoothed_L)
        p.body_length = self.smoothed_L

        # --- Độ trải dọc & khung bao chỉ tính trên các điểm lõi NHÌN THẤY ---
        core_names = ['nose', 'left_shoulder', 'right_shoulder', 'left_hip', 'right_hip',
                      'left_knee', 'right_knee', 'left_ankle', 'right_ankle']
        core = [getattr(p, n) for n in core_names if p.visibility.get(n, 0.0) >= vis_th]
        if len(core) < 3:
            core = [getattr(p, n) for n in core_names]
        xs = [c[0] for c in core]
        ys = [c[1] for c in core]
        p.body_height = max(ys) - min(ys)
        bbox_w = (max(xs) - min(xs)) * aspect
        p.bbox_aspect = bbox_w / p.body_height if p.body_height > 1e-6 else 0.0
        p.height_ratio = p.body_height / p.body_length

        if hips_visible:
            dx = abs(shoulder_c[0] - hip_c[0]) * aspect
            dy = abs(shoulder_c[1] - hip_c[1])
            p.body_angle = math.degrees(math.atan2(dy, dx))
        else:
            dx = abs(p.nose[0] - shoulder_c[0]) * aspect
            dy = abs(shoulder_c[1] - p.nose[1])
            p.body_angle = math.degrees(math.atan2(dy, dx))
            demo = getattr(config, 'DEMO_MODE', False)
            if demo and (p.body_angle < config.LYING_ANGLE or p.nose[1] > 0.52 or (shoulder_c[1] - p.nose[1]) < 0.08):
                p.height_ratio = min(p.height_ratio, 0.30)
            elif shoulder_c[1] - p.nose[1] > 0.03 and p.nose[1] < 0.78:
                p.height_ratio = max(p.height_ratio, 0.68)
                p.bbox_aspect = min(p.bbox_aspect, 0.65)

    @staticmethod
    def classify_posture(p: PoseData) -> str:
        """Phân loại tư thế tức thời từ góc thân, height_ratio và khung bao."""
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        hips_visible = (
            p.visibility.get('left_hip', 0.0) >= vis_th or
            p.visibility.get('right_hip', 0.0) >= vis_th
        )
        demo = getattr(config, 'DEMO_MODE', False)
        if not hips_visible:
            shoulder_y = p.torso_center[1]
            if demo and (p.body_angle < config.LYING_ANGLE or p.nose[1] > 0.52 or (shoulder_y - p.nose[1]) < 0.08):
                return "lying"
            if (shoulder_y - p.nose[1] > 0.03) and p.nose[1] < 0.78:
                return "sitting"

        if p.height_ratio < config.CRUMPLED_HEIGHT_RATIO:
            return "lying"
        if p.body_angle < config.LYING_ANGLE and (
                demo or p.height_ratio < config.LYING_HEIGHT_RATIO or p.bbox_aspect > config.LYING_ASPECT_RATIO):
            return "lying"
        if p.body_angle >= config.UPRIGHT_ANGLE and p.height_ratio >= config.UPRIGHT_HEIGHT_RATIO:
            return "upright"
        return "sitting"

    def _update_posture(self, p: PoseData, now: float) -> str:
        raw = self.classify_posture(p)
        if self.stable_posture == "unknown":
            self.stable_posture = raw
            self.candidate_posture = raw
            self.candidate_since = now
            return raw
        if raw != self.candidate_posture or self.candidate_since is None:
            self.candidate_posture = raw
            self.candidate_since = now
        if (raw != self.stable_posture and
                now - self.candidate_since >= getattr(config, 'POSTURE_STABLE_SECONDS', 0.25)):
            self.stable_posture = raw
        return self.stable_posture

    def draw_landmarks(self, frame: np.ndarray, pose_data: PoseData) -> np.ndarray:
        """
        Vẽ khung xương lên hình ảnh (Mượt mà + Glowing Aesthetic).
        """
        with self._lock:
            output_frame = frame.copy()
            if pose_data.is_detected and pose_data.landmarks:
                h, w = output_frame.shape[:2]

                if self.smoothed_landmarks is None:
                    self.smoothed_landmarks = [(lm.x, lm.y, lm.visibility) for lm in pose_data.landmarks]
                else:
                    alpha = 0.6
                    new_smoothed = []
                    for i, lm in enumerate(pose_data.landmarks):
                        old_x, old_y, old_v = self.smoothed_landmarks[i]
                        if lm.visibility > config.MIN_LANDMARK_VISIBILITY and old_v < config.MIN_LANDMARK_VISIBILITY:
                            new_smoothed.append((lm.x, lm.y, lm.visibility))
                        else:
                            sx = old_x + alpha * (lm.x - old_x)
                            sy = old_y + alpha * (lm.y - old_y)
                            new_smoothed.append((sx, sy, lm.visibility))
                    self.smoothed_landmarks = new_smoothed

                overlay = output_frame.copy()

                connections_body = [
                    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
                    (11, 23), (12, 24), (23, 24),
                    (23, 25), (25, 27), (24, 26), (26, 28)
                ]
                connections_face = [
                    (1, 2), (2, 3),
                    (4, 5), (5, 6),
                    (9, 10)
                ]

                def get_pt(idx):
                    x, y, v = self.smoothed_landmarks[idx]
                    return (int(x * w), int(y * h)) if v > config.MIN_LANDMARK_VISIBILITY else None

                for connection in connections_body:
                    p1, p2 = get_pt(connection[0]), get_pt(connection[1])
                    if p1 and p2:
                        cv2.line(overlay, p1, p2, (255, 191, 0), 4, cv2.LINE_AA)
                        cv2.line(output_frame, p1, p2, (255, 255, 100), 1, cv2.LINE_AA)

                for connection in connections_face:
                    p1, p2 = get_pt(connection[0]), get_pt(connection[1])
                    if p1 and p2:
                        cv2.line(overlay, p1, p2, (200, 0, 255), 2, cv2.LINE_AA)
                        cv2.line(output_frame, p1, p2, (255, 100, 255), 1, cv2.LINE_AA)

                cv2.addWeighted(overlay, 0.4, output_frame, 0.6, 0, output_frame)

                for i in range(len(self.smoothed_landmarks)):
                    pt = get_pt(i)
                    if not pt:
                        continue

                    if i <= 10:
                        cv2.circle(output_frame, pt, 2, (255, 100, 255), -1, cv2.LINE_AA)
                    elif 15 <= i <= 22:
                        cv2.circle(output_frame, pt, 3, (0, 165, 255), -1, cv2.LINE_AA)
                        cv2.circle(output_frame, pt, 1, (255, 255, 255), -1, cv2.LINE_AA)
                    else:
                        cv2.circle(output_frame, pt, 3, (255, 191, 0), -1, cv2.LINE_AA)
                        cv2.circle(output_frame, pt, 1, (255, 255, 255), -1, cv2.LINE_AA)

            return output_frame

    def close(self):
        """Giải phóng tài nguyên."""
        with self._lock:
            self._closed = True
            if self.detector is not None:
                try:
                    self.detector.close()
                except Exception:
                    pass
                self.detector = None
