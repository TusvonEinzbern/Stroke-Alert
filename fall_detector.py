import time
import numpy as np
from collections import deque
from typing import Optional

from models import PoseData, DetectionEvent
import config


class FallDetector:
    """
    Phát hiện té ngã dựa trên:
      1. Vận tốc rơi dọc cực đại trong cửa sổ thời gian (FALL_VELOCITY_WINDOW), chuẩn hóa theo L
      2. Chuyển sang tư thế nằm/gục (hoặc ngã trượt / khuỵu thẳng hướng camera) trong cửa sổ thời gian
      3. Xác nhận đứng dậy bền vững (FALL_GETUP_CONFIRM) để tránh bóng ma làm hủy báo động
      4. Cảnh báo mất dấu người (FALL_LOST_TIMEOUT) nếu ngã xuống sàn khuất góc camera
    """
    def __init__(self):
        # Lịch sử: (timestamp, nose_y, shoulder_y, torso_y, body_length, height_ratio, body_angle, hips_visible, torso_x)
        self.history = deque(maxlen=150)
        self.state = "STANDING"  # STANDING, FALLING, ON_FLOOR, CONFIRMED_FALL
        self.fall_start_time: Optional[float] = None
        self.on_floor_time: Optional[float] = None
        self.getup_start_time: Optional[float] = None
        self.peak_velocity = 0.0
        self.last_seen_time: Optional[float] = None
        self.lost_alert_sent = False
        self.last_torso_pos = (0.5, 0.5)
        self.last_h_ratio = 1.0

    def reset(self):
        """Xóa trạng thái và dữ liệu lịch sử."""
        self.history.clear()
        self.state = "STANDING"
        self.fall_start_time = None
        self.on_floor_time = None
        self.getup_start_time = None
        self.peak_velocity = 0.0
        self.last_seen_time = None
        self.lost_alert_sent = False
        self.last_torso_pos = (0.5, 0.5)
        self.last_h_ratio = 1.0

    def update(self, pose_data: PoseData, frame: np.ndarray = None, timestamp: Optional[float] = None) -> Optional[DetectionEvent]:
        if timestamp is not None:
            now = float(timestamp)
        elif pose_data is not None and pose_data.timestamp is not None:
            now = float(pose_data.timestamp)
        else:
            now = time.time()
        det_window = getattr(config, 'FALL_DETECTION_WINDOW', 2.0)

        # Trường hợp mất dấu người sau khi ngã (rơi khuất gầm bàn / góc khuất sàn)
        if not pose_data or not pose_data.is_detected:
            lost_timeout = getattr(config, 'FALL_LOST_TIMEOUT', 5.0)
            if not self.lost_alert_sent and self.last_seen_time is not None:
                on_floor_lost = (self.state == "ON_FLOOR") and (now - self.last_seen_time) >= lost_timeout
                falling_lost = (
                    self.state == "FALLING"
                    and self.fall_start_time is not None
                    and (now - self.last_seen_time) >= lost_timeout
                    and (now - self.fall_start_time) <= (det_window + lost_timeout)
                    and (0.08 <= self.last_torso_pos[0] <= 0.92)
                    and (self.last_torso_pos[1] >= 0.55 or self.last_h_ratio < 0.65)
                )
                if on_floor_lost or falling_lost:
                    self.lost_alert_sent = True
                    self.state = "CONFIRMED_FALL"
                    return DetectionEvent(
                        event_type='fall',
                        confidence=0.85,
                        severity='critical',
                        timestamp=now,
                        description=f"CẢNH BÁO ĐỘT QUỴ: Phát hiện rơi nhanh ({self.peak_velocity:.2f} L/s) rồi mất dấu khỏi khung hình quá {lost_timeout:.0f}s!"
                    )
                elif self.state == "FALLING" and (now - self.last_seen_time) > det_window:
                    # Đi ra khỏi rìa khung hình sau khi cúi -> hủy trạng thái FALLING
                    self.state = "STANDING"
                    self.peak_velocity = 0.0
            return None

        self.last_seen_time = now
        self.lost_alert_sent = False

        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        hips_visible = pose_data.is_visible('left_hip', vis_th) or pose_data.is_visible('right_hip', vis_th)
        L = max(pose_data.body_length, 0.15)
        h_ratio = pose_data.height_ratio if pose_data.height_ratio > 0 else (pose_data.body_height / L)
        shoulder_y = pose_data.shoulder_center[1]

        self.history.append((
            now, pose_data.nose_y, shoulder_y, pose_data.torso_y,
            L, h_ratio, pose_data.body_angle, hips_visible, pose_data.torso_center[0]
        ))
        self.last_torso_pos = pose_data.torso_center
        self.last_h_ratio = h_ratio

        # Dọn lịch sử quá 4 giây
        while self.history and (now - self.history[0][0]) > 4.0:
            self.history.popleft()

        if len(self.history) < 3:
            return None

        velocity = self._calculate_velocity(now)
        if pose_data.posture in ("upright", "sitting", "lying"):
            is_lying = (pose_data.posture == "lying")
        else:
            is_lying = (
                pose_data.body_angle < config.LYING_ANGLE or
                pose_data.bbox_aspect > config.LYING_ASPECT_RATIO or
                h_ratio < config.CRUMPLED_HEIGHT_RATIO
            )

        # Thresholds
        vel_thresh = getattr(config, 'FALL_VELOCITY_THRESHOLD', 1.2)
        rec_timeout = getattr(config, 'FALL_RECOVERY_TIMEOUT', 3.0)
        getup_confirm = getattr(config, 'FALL_GETUP_CONFIRM', 1.0)

        # Máy trạng thái (Finite State Machine)
        if self.state == "STANDING":
            # 1. Rơi nhanh + cơ thể nghiêng hoặc sụp xuống
            if velocity >= vel_thresh and (pose_data.body_angle < config.UPRIGHT_ANGLE or h_ratio < 0.75):
                self.state = "FALLING"
                self.fall_start_time = now
                self.peak_velocity = velocity
                self.getup_start_time = None
            # 2. Ngã trượt chậm hoặc ngã gục thẳng hướng camera (chuyển từ đứng/ngồi sang nằm)
            elif is_lying:
                recent = [item for item in self.history if (now - item[0]) <= 2.5]
                if recent:
                    had_upright_or_sitting = any(item[5] >= 0.60 or item[6] >= 55.0 for item in recent)
                    max_recent_h_ratio = max(item[5] for item in recent)
                    if had_upright_or_sitting and (
                        velocity >= vel_thresh * 0.45
                        or h_ratio < config.CRUMPLED_HEIGHT_RATIO
                        or (max_recent_h_ratio - h_ratio) >= 0.35
                    ):
                        self.state = "ON_FLOOR"
                        self.on_floor_time = now
                        self.peak_velocity = max(velocity, vel_thresh * 0.5)
                        self.getup_start_time = None

        elif self.state == "FALLING":
            self.peak_velocity = max(self.peak_velocity, velocity)
            if is_lying:
                self.state = "ON_FLOOR"
                self.on_floor_time = now
                self.getup_start_time = None
            elif self.fall_start_time is not None and (now - self.fall_start_time) > det_window:
                # Rơi nhanh nhưng đã dừng lại ở tư thế ngồi/đứng (ví dụ ngồi phịch xuống ghế)
                self.state = "STANDING"
                self.peak_velocity = 0.0

        elif self.state == "ON_FLOOR":
            if not is_lying:
                if self.getup_start_time is None:
                    self.getup_start_time = now
                elif (now - self.getup_start_time) >= getup_confirm:
                    self.state = "STANDING"
                    self.peak_velocity = 0.0
                    self.getup_start_time = None
            else:
                self.getup_start_time = None
                if self.on_floor_time is not None and (now - self.on_floor_time) >= rec_timeout:
                    self.state = "CONFIRMED_FALL"

                    base_conf = 0.65
                    if self.peak_velocity >= vel_thresh * 1.5:
                        base_conf += 0.15
                    if pose_data.body_angle < (config.LYING_ANGLE * 0.6):
                        base_conf += 0.10
                    if h_ratio < config.CRUMPLED_HEIGHT_RATIO:
                        base_conf += 0.10

                    final_conf = min(0.99, base_conf)
                    return DetectionEvent(
                        event_type='fall',
                        confidence=final_conf,
                        severity='critical' if final_conf >= 0.8 else 'high',
                        timestamp=now,
                        description=f"CẢNH BÁO ĐỘT QUỴ: Phát hiện té ngã đột ngột! Vận tốc rơi: {self.peak_velocity:.2f} L/s, Góc thân: {pose_data.body_angle:.1f}°"
                    )

        elif self.state == "CONFIRMED_FALL":
            recovered = (pose_data.posture == "upright") or (
                getattr(config, 'DEMO_MODE', False) and not hips_visible and not is_lying
            )
            if recovered:
                if self.getup_start_time is None:
                    self.getup_start_time = now
                elif (now - self.getup_start_time) >= getup_confirm:
                    self.state = "STANDING"
                    self.peak_velocity = 0.0
                    self.getup_start_time = None
            else:
                self.getup_start_time = None

        return None

    def _calculate_velocity(self, now: float) -> float:
        """
        Tính vận tốc hạ thấp trọng tâm (đơn vị: L / giây) trong cửa sổ FALL_VELOCITY_WINDOW (~0.35s).
        Chỉ dùng torso_y khi cả 2 mẫu đều thấy hông; ngược lại dùng shoulder_y để tránh gai vận tốc giả.
        """
        window = getattr(config, 'FALL_VELOCITY_WINDOW', 0.35)
        target_time = now - window

        start_item = None
        for item in self.history:
            if item[0] <= target_time:
                start_item = item
            else:
                if start_item is None:
                    start_item = item
                break

        end_item = self.history[-1]
        if start_item is None or start_item is end_item:
            return 0.0

        dt = end_item[0] - start_item[0]
        if dt < 0.05:
            return 0.0

        L = max(end_item[4], 0.15)
        if start_item[7] and end_item[7]:
            dy_body = end_item[3] - start_item[3]
        else:
            dy_body = end_item[2] - start_item[2]
        dy_nose = end_item[1] - start_item[1]

        drop_L = max(dy_body, dy_nose * 0.85) / L
        if drop_L <= 0:
            return 0.0

        return drop_L / dt
