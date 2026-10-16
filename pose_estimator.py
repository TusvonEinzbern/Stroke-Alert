import cv2
import math
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.components.containers.landmark import NormalizedLandmark
import time
from typing import Tuple, List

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
    - Trích xuất landmarks thô (MediaPipe VIDEO mode đã tự làm mượt theo thời gian),
      KHÔNG lọc thêm ở tầng phát hiện để giữ nguyên dao động tần số cao (co giật).
    - Tính thang đo chuẩn L (chiều dài khung xương) và phân loại tư thế có chống nhiễu.
    Việc làm mượt chỉ áp dụng khi VẼ khung xương (draw_landmarks).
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

        self.last_timestamp_ms = 0            # Timestamp (ms) gửi cho MediaPipe - phải tăng dần
        self.last_visible_xyz = [None] * 33   # Giữ vị trí cuối cùng nhìn thấy của từng điểm
        self.smoothed_L = None                # L đã làm mượt (EMA)

        # Bộ lọc tư thế có độ trễ (hysteresis) chống nhấp nháy
        self.stable_posture = "unknown"
        self.candidate_posture = "unknown"
        self.candidate_since = 0.0

    # ------------------------------------------------------------------ #
    def process_frame(self, frame: np.ndarray) -> PoseData:
        """Xử lý một khung hình (BGR) → PoseData."""
        image_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_rgb)

        now = time.time()
        timestamp_ms = int(now * 1000)
        if timestamp_ms <= self.last_timestamp_ms:
            timestamp_ms = self.last_timestamp_ms + 1
        self.last_timestamp_ms = timestamp_ms

        results = self.detector.detect_for_video(mp_image, timestamp_ms)
        pose_data = PoseData(timestamp=now)

        if not results.pose_landmarks:
            pose_data.is_detected = False
            pose_data.posture = "unknown"
            return pose_data

        pose_data.is_detected = True
        raw_landmarks = results.pose_landmarks[0]
        vis_th = config.MIN_LANDMARK_VISIBILITY

        # Điểm bị che: giữ vị trí nhìn thấy gần nhất (không ngoại suy để tránh trôi)
        landmarks = []
        for i, lm in enumerate(raw_landmarks):
            vis = lm.visibility if lm.visibility is not None else 0.0
            if vis >= vis_th or self.last_visible_xyz[i] is None:
                self.last_visible_xyz[i] = (lm.x, lm.y, lm.z)
                x, y, z = lm.x, lm.y, lm.z
            else:
                x, y, z = self.last_visible_xyz[i]
            landmarks.append(NormalizedLandmark(x=x, y=y, z=z, visibility=vis, presence=lm.presence))
        pose_data.landmarks = landmarks

        vis_scores = [lm.visibility or 0.0 for lm in landmarks]
        pose_data.detection_confidence = float(np.mean(vis_scores))

        for name, idx in KEYPOINT_INDEX.items():
            setattr(pose_data, name, (landmarks[idx].x, landmarks[idx].y))
            pose_data.visibility[name] = vis_scores[idx]

        self._compute_metrics(pose_data, vis_th)
        pose_data.posture = self._update_posture(pose_data, now)
        return pose_data

    # ------------------------------------------------------------------ #
    def _compute_metrics(self, p: PoseData, vis_th: float):
        def dist(a, b):
            return math.hypot(a[0] - b[0], a[1] - b[1])

        def vis(*names):
            return all(p.visibility.get(n, 0.0) >= vis_th for n in names)

        shoulder_c, hip_c = p.shoulder_center, p.hip_center
        p.torso_center = ((shoulder_c[0] + hip_c[0]) / 2, (shoulder_c[1] + hip_c[1]) / 2)

        hips_visible = (
            p.visibility.get('left_hip', 0.0) >= vis_th or
            p.visibility.get('right_hip', 0.0) >= vis_th
        )

        # --- L: chiều dài khung xương 2D (bất biến theo khoảng cách & gần bất biến theo tư thế)
        torso_len = dist(shoulder_c, hip_c)
        head_len = dist(p.nose, shoulder_c)
        shoulder_w = dist(p.left_shoulder, p.right_shoulder)
        leg_lens = []
        for side in ('left', 'right'):
            hip, knee, ankle = (getattr(p, f'{side}_hip'), getattr(p, f'{side}_knee'),
                                getattr(p, f'{side}_ankle'))
            if vis(f'{side}_knee', f'{side}_ankle'):
                leg_lens.append(dist(hip, knee) + dist(knee, ankle))
        if leg_lens:
            raw_L = head_len + torso_len + max(leg_lens)
        elif hips_visible:
            raw_L = torso_len / TORSO_TO_L_RATIO   # Ước lượng khi thấy thân trên + hông
        else:
            # Chỉ thấy đầu & vai (ngồi gần webcam): ước lượng L từ bề rộng vai và khoảng cách đầu-vai
            raw_L = max(shoulder_w * 2.6, head_len * 4.5, 0.45)

        raw_L = max(raw_L, 1e-3)
        if self.smoothed_L is None:
            self.smoothed_L = raw_L
        else:
            self.smoothed_L += 0.2 * (raw_L - self.smoothed_L)
        p.body_length = self.smoothed_L

        # --- Độ trải dọc & khung bao chỉ tính trên các điểm lõi NHÌN THẤY (bỏ cánh tay)
        core_names = ['nose', 'left_shoulder', 'right_shoulder', 'left_hip', 'right_hip',
                      'left_knee', 'right_knee', 'left_ankle', 'right_ankle']
        core = [getattr(p, n) for n in core_names if p.visibility.get(n, 0.0) >= vis_th]
        if len(core) < 3:
            core = [getattr(p, n) for n in core_names]
        xs = [c[0] for c in core]
        ys = [c[1] for c in core]
        p.body_height = max(ys) - min(ys)
        bbox_w = max(xs) - min(xs)
        p.bbox_aspect = bbox_w / p.body_height if p.body_height > 1e-6 else 0.0
        p.height_ratio = p.body_height / p.body_length

        if hips_visible:
            dx = abs(shoulder_c[0] - hip_c[0])
            dy = abs(shoulder_c[1] - hip_c[1])
            p.body_angle = math.degrees(math.atan2(dy, dx))
        else:
            # Khi hông khuất bên dưới khung hình webcam, tính góc trục thân trên từ mũi -> tâm vai
            dx = abs(p.nose[0] - shoulder_c[0])
            dy = abs(shoulder_c[1] - p.nose[1])
            p.body_angle = math.degrees(math.atan2(dy, dx))
            demo = getattr(config, 'DEMO_MODE', False)
            # Ở chế độ thường: chỉ cần đầu trên vai là đang ngồi.
            # Ở chế độ DEMO: nếu nghiêng đầu/vai (< LYING_ANGLE) hoặc cúi thấp đầu (nose_y > 0.52) -> cho phép nhận diện nằm/gục ngay tại bàn!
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
            if demo and (p.body_angle < config.LYING_ANGLE or p.nose[1] > 0.52 or (p.shoulder_center[1] - p.nose[1]) < 0.08):
                return "lying"
            if (p.shoulder_center[1] - p.nose[1] > 0.03) and p.nose[1] < 0.78:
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
        if raw != self.candidate_posture:
            self.candidate_posture = raw
            self.candidate_since = now
        if (raw != self.stable_posture and
                now - self.candidate_since >= getattr(config, 'POSTURE_STABLE_SECONDS', 0.25)):
            self.stable_posture = raw
        return self.stable_posture


    def draw_landmarks(self, frame: np.ndarray, pose_data: PoseData) -> np.ndarray:
        """
        Vẽ khung xương lên hình ảnh (Mượt mà + Nịnh mắt / Glowing Aesthetic).
        """
        output_frame = frame.copy()
        if pose_data.is_detected and pose_data.landmarks:
            h, w = output_frame.shape[:2]

            # Khởi tạo mảng lưu trữ landmarks đã làm mượt (Smoothing bằng EMA)
            if not hasattr(self, 'smoothed_landmarks') or self.smoothed_landmarks is None:
                self.smoothed_landmarks = [(lm.x, lm.y, lm.visibility) for lm in pose_data.landmarks]
            else:
                alpha = 0.6 # Hệ số làm mượt (0 < alpha <= 1, nhỏ thì mượt hơn nhưng chậm hơn)
                new_smoothed = []
                for i, lm in enumerate(pose_data.landmarks):
                    old_x, old_y, old_v = self.smoothed_landmarks[i]
                    # Nếu điểm ảnh vừa xuất hiện trở lại, không làm mượt (tránh bóng mờ)
                    if lm.visibility > config.MIN_LANDMARK_VISIBILITY and old_v < config.MIN_LANDMARK_VISIBILITY:
                        new_smoothed.append((lm.x, lm.y, lm.visibility))
                    else:
                        sx = old_x + alpha * (lm.x - old_x)
                        sy = old_y + alpha * (lm.y - old_y)
                        new_smoothed.append((sx, sy, lm.visibility))
                self.smoothed_landmarks = new_smoothed

            # --- KHỞI TẠO LỚP ĐỔ BÓNG (GLOW LAYER) ---
            overlay = output_frame.copy()

            # Các định nghĩa nối xương
            connections_body = [
                (11, 12), (11, 13), (13, 15), (12, 14), (14, 16), # tay và vai
                (11, 23), (12, 24), (23, 24), # thân
                (23, 25), (25, 27), (24, 26), (26, 28) # chân
            ]
            
            # Khuôn mắt trái (1,2,3), Mắt phải (4,5,6), Khuôn miệng (9,10)
            connections_face = [
                (1, 2), (2, 3), # Mắt trái
                (4, 5), (5, 6), # Mắt phải
                (9, 10)         # Miệng
            ]

            # Helper function để lấy tọa độ
            def get_pt(idx):
                x, y, v = self.smoothed_landmarks[idx]
                return (int(x * w), int(y * h)) if v > config.MIN_LANDMARK_VISIBILITY else None

            # 1. Vẽ các đường nối thân (Neon Teal) - Viền mỏng lại
            for connection in connections_body:
                p1, p2 = get_pt(connection[0]), get_pt(connection[1])
                if p1 and p2:
                    # Đường Glow mỏng
                    cv2.line(overlay, p1, p2, (255, 191, 0), 4, cv2.LINE_AA) 
                    # Đường Core 
                    cv2.line(output_frame, p1, p2, (255, 255, 100), 1, cv2.LINE_AA)

            # 2. Vẽ các đường nối khuôn mặt (Neon Pink/Purple) - Phân tách rõ ràng
            for connection in connections_face:
                p1, p2 = get_pt(connection[0]), get_pt(connection[1])
                if p1 and p2:
                    cv2.line(overlay, p1, p2, (200, 0, 255), 2, cv2.LINE_AA)
                    cv2.line(output_frame, p1, p2, (255, 100, 255), 1, cv2.LINE_AA)

            # --- TRỘN LỚP GLOW VỚI FRAME GỐC ---
            cv2.addWeighted(overlay, 0.4, output_frame, 0.6, 0, output_frame)

            # 3. Vẽ các chấm khớp cực kỳ thanh mảnh (Loại bỏ chấm to)
            for i in range(len(self.smoothed_landmarks)):
                pt = get_pt(i)
                if not pt: continue

                if i in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]:
                    # Mắt, mũi, miệng -> Chấm siêu nhỏ
                    cv2.circle(output_frame, pt, 2, (255, 100, 255), -1, cv2.LINE_AA)
                
                elif i in [15, 16, 17, 18, 19, 20, 21, 22]:
                    # Bàn tay, ngón tay -> Chấm nhỏ màu cam
                    cv2.circle(output_frame, pt, 3, (0, 165, 255), -1, cv2.LINE_AA) 
                    cv2.circle(output_frame, pt, 1, (255, 255, 255), -1, cv2.LINE_AA)

                else:
                    # Các khớp thân/chân -> Chấm nhỏ tinh tế
                    cv2.circle(output_frame, pt, 3, (255, 191, 0), -1, cv2.LINE_AA)
                    cv2.circle(output_frame, pt, 1, (255, 255, 255), -1, cv2.LINE_AA)

        return output_frame

    def close(self):
        """Giải phóng tài nguyên."""
        self.detector.close()
