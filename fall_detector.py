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
      2. Chuyển sang tư thế nằm/gục (posture == 'lying') trong FALL_DETECTION_WINDOW
      3. Xác nhận đứng dậy bền vững (FALL_GETUP_CONFIRM) để tránh bóng ma làm hủy báo động
      4. Cảnh báo mất dấu người (FALL_LOST_TIMEOUT) nếu rơi khỏi khung hình camera
    """
    def __init__(self):
        # Lịch sử theo thời gian: (timestamp, nose_y, torso_y, body_length, height_ratio, body_angle)
        self.history = deque(maxlen=150)
        self.state = "STANDING"  # STANDING, FALLING, ON_FLOOR, CONFIRMED_FALL
        self.fall_start_time = 0.0
        self.on_floor_time = 0.0
        self.getup_start_time = 0.0
        self.peak_velocity = 0.0
        self.last_seen_time = 0.0
        self.lost_alert_sent = False

    def reset(self):
        """Xóa trạng thái và dữ liệu lịch sử."""
        self.history.clear()
        self.state = "STANDING"
        self.fall_start_time = 0.0
        self.on_floor_time = 0.0
        self.getup_start_time = 0.0
        self.peak_velocity = 0.0
        self.last_seen_time = 0.0
        self.lost_alert_sent = False

    def update(self, pose_data: PoseData, frame: np.ndarray = None) -> Optional[DetectionEvent]:
        now = pose_data.timestamp if pose_data and pose_data.timestamp > 0 else time.time()

        # Trường hợp mất dấu người ngay sau khi đang rơi nhanh (rơi khuất gầm bàn / góc khuất camera)
        if not pose_data or not pose_data.is_detected:
            if self.state in ("FALLING", "ON_FLOOR") and not self.lost_alert_sent:
                lost_timeout = getattr(config, 'FALL_LOST_TIMEOUT', 5.0)
                if self.last_seen_time > 0 and (now - self.last_seen_time) >= lost_timeout:
                    self.lost_alert_sent = True
                    self.state = "CONFIRMED_FALL"
                    return DetectionEvent(
                        event_type='fall',
                        confidence=0.85,
                        severity='critical',
                        timestamp=now,
                        description=f"CẢNH BÁO ĐỘT QUỴ: Phát hiện rơi nhanh ({self.peak_velocity:.2f} L/s) rồi mất dấu khỏi khung hình quá {lost_timeout:.0f}s!"
                    )
            return None

        self.last_seen_time = now
        self.lost_alert_sent = False

        L = max(pose_data.body_length, 0.15)
        h_ratio = pose_data.height_ratio if pose_data.height_ratio > 0 else (pose_data.body_height / L)
        self.history.append((now, pose_data.nose_y, pose_data.torso_y, L, h_ratio, pose_data.body_angle))

        # Dọn lịch sử quá 4 giây
        while self.history and (now - self.history[0][0]) > 4.0:
            self.history.popleft()

        if len(self.history) < 3:
            return None

        velocity = self._calculate_velocity(now)
        if pose_data.posture in ("upright", "sitting", "lying"):
            is_lying = (pose_data.posture == "lying")
            is_upright = (pose_data.posture in ("upright", "sitting"))
        else:
            is_lying = (
                pose_data.body_angle < config.LYING_ANGLE or
                pose_data.bbox_aspect > config.LYING_ASPECT_RATIO or
                h_ratio < config.CRUMPLED_HEIGHT_RATIO
            )
            is_upright = (
                pose_data.body_angle >= config.UPRIGHT_ANGLE and h_ratio >= config.UPRIGHT_HEIGHT_RATIO
            )

        # Thresholds
        vel_thresh = getattr(config, 'FALL_VELOCITY_THRESHOLD', 1.2)
        det_window = getattr(config, 'FALL_DETECTION_WINDOW', 2.0)
        rec_timeout = getattr(config, 'FALL_RECOVERY_TIMEOUT', 3.0)
        getup_confirm = getattr(config, 'FALL_GETUP_CONFIRM', 1.0)

        # Máy trạng thái (Finite State Machine)
        if self.state == "STANDING":
            # Bắt đầu rơi nhanh + cơ thể nghiêng hoặc sụp xuống
            if velocity >= vel_thresh and (pose_data.body_angle < config.UPRIGHT_ANGLE or h_ratio < 0.75):
                self.state = "FALLING"
                self.fall_start_time = now
                self.peak_velocity = velocity
                self.getup_start_time = 0.0

        elif self.state == "FALLING":
            self.peak_velocity = max(self.peak_velocity, velocity)
            if is_lying:
                self.state = "ON_FLOOR"
                self.on_floor_time = now
                self.getup_start_time = 0.0
            elif (now - self.fall_start_time) > det_window:
                # Rơi nhanh nhưng đã dừng lại ở tư thế ngồi/đứng (ví dụ ngồi phịch xuống ghế)
                self.state = "STANDING"
                self.peak_velocity = 0.0

        elif self.state == "ON_FLOOR":
            if not is_lying:
                # Kiểm tra xem có thực sự đứng/ngồi dậy bền vững hay chỉ là nhiễu 1 frame
                if self.getup_start_time == 0.0:
                    self.getup_start_time = now
                elif (now - self.getup_start_time) >= getup_confirm:
                    self.state = "STANDING"
                    self.peak_velocity = 0.0
                    self.getup_start_time = 0.0
            else:
                self.getup_start_time = 0.0
                if (now - self.on_floor_time) >= rec_timeout:
                    self.state = "CONFIRMED_FALL"

                    # Tính toán độ tin cậy (Confidence)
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
            if is_upright:
                if self.getup_start_time == 0.0:
                    self.getup_start_time = now
                elif (now - self.getup_start_time) >= getup_confirm:
                    self.state = "STANDING"
                    self.peak_velocity = 0.0
                    self.getup_start_time = 0.0
            else:
                self.getup_start_time = 0.0

        return None

    def _calculate_velocity(self, now: float) -> float:
        """
        Tính vận tốc hạ thấp trọng tâm (đơn vị: L / giây) trong cửa sổ FALL_VELOCITY_WINDOW (~0.3s).
        Kết hợp vận tốc của cả thân (torso) và đầu (nose) để bắt nhạy cả ngã ngửa lẫn khuỵu gối.
        """
        window = getattr(config, 'FALL_VELOCITY_WINDOW', 0.35)
        target_time = now - window

        # Tìm mẫu gần với target_time nhất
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

        L = max(end_item[3], 0.15)
        dy_torso = end_item[2] - start_item[2]
        dy_nose = end_item[1] - start_item[1]

        # Lấy độ rơi lớn hơn giữa đầu và thân (chuẩn hóa theo chiều dài cơ thể L)
        drop_L = max(dy_torso, dy_nose * 0.85) / L
        if drop_L <= 0:
            return 0.0

        return drop_L / dt
