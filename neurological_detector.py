import time
import math
import numpy as np
from collections import deque
from typing import Optional, Dict

from models import PoseData, DetectionEvent
import config


class NeurologicalDetector:
    """
    Phát hiện các dấu hiệu thần kinh với độ chính xác cao và chống báo giả:
    1. Co giật toàn thân (Seizure):
       - Sử dụng thuật toán đếm đỉnh/đáy với dải trễ (Hysteresis Peak-Valley Counter) chuẩn hóa theo L
       - Kiểm tra trên cả 2 trục X và Y
       - Kiểm tra độ dịch chuyển thân người (SEIZURE_MAX_TORSO_SHIFT) để loại trừ đi bộ / tập thể dục
       - Chỉ tính các điểm mốc nhìn thấy rõ (visibility >= MIN_LANDMARK_VISIBILITY)
    2. Rối loạn vận động / Tiền đột quỵ (TIA / Ataxia):
       - Phát hiện rung giật cổ tay tần số cao tại chỗ khi đang ngồi/đứng, yêu cầu kéo dài tối thiểu để chống nhiễu
    """
    PARTS = ('left_wrist', 'right_wrist', 'left_ankle', 'right_ankle', 'left_knee', 'right_knee', 'nose')

    def __init__(self):
        self.history: Dict[str, deque] = {k: deque(maxlen=180) for k in self.PARTS}
        self.torso_history: deque = deque(maxlen=180)
        self.window_size = getattr(config, 'SEIZURE_WINDOW_SECONDS', 3.0)
        self.seizure_active_since: Optional[float] = None
        self.tia_active_since: Optional[float] = None
        self.last_seizure_emit: Optional[float] = None
        self.last_tia_emit: Optional[float] = None

    def reset(self):
        for k in self.history:
            self.history[k].clear()
        self.torso_history.clear()
        self.seizure_active_since = None
        self.tia_active_since = None
        self.last_seizure_emit = None
        self.last_tia_emit = None

    def update(self, pose_data: PoseData, frame: np.ndarray = None, timestamp: Optional[float] = None) -> Optional[DetectionEvent]:
        if not pose_data or not pose_data.is_detected:
            self.seizure_active_since = None
            self.tia_active_since = None
            return None

        if timestamp is not None:
            now = float(timestamp)
        elif pose_data.timestamp is not None:
            now = float(pose_data.timestamp)
        else:
            now = time.time()
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        L = max(pose_data.body_length, 0.15)

        # Lưu lịch sử các điểm mốc có độ hiển thị tốt
        for part in self.PARTS:
            if pose_data.is_visible(part, vis_th):
                pt = getattr(pose_data, part)
                self.history[part].append((now, pt[0], pt[1]))

        self.torso_history.append((now, pose_data.torso_center[0], pose_data.torso_center[1]))

        # Cắt bỏ các mẫu nằm ngoài cửa sổ trượt
        cutoff = now - self.window_size
        for part in self.PARTS:
            while self.history[part] and self.history[part][0][0] < cutoff:
                self.history[part].popleft()
        while self.torso_history and self.torso_history[0][0] < cutoff:
            self.torso_history.popleft()

        # Kiểm tra nếu thân người đang di chuyển xa -> đang đi lại, không phải co giật hay TIA
        if len(self.torso_history) >= 5:
            tx = [item[1] for item in self.torso_history]
            ty = [item[2] for item in self.torso_history]
            torso_shift_L = math.hypot(max(tx) - min(tx), max(ty) - min(ty)) / L
            if torso_shift_L > getattr(config, 'SEIZURE_MAX_TORSO_SHIFT', 0.25):
                self.seizure_active_since = None
                self.tia_active_since = None
                return None

        is_lying = (pose_data.posture == "lying") or (
            pose_data.body_angle < config.LYING_ANGLE or
            pose_data.bbox_aspect > config.LYING_ASPECT_RATIO or
            (0 < pose_data.height_ratio < config.CRUMPLED_HEIGHT_RATIO)
        )

        # Thông số ngưỡng
        demo = getattr(config, 'DEMO_MODE', False)
        freq_min = getattr(config, 'SEIZURE_FREQUENCY_MIN', 2.0)
        hyst_L = getattr(config, 'SEIZURE_HYSTERESIS', 0.035)
        hyst_norm = hyst_L * L
        min_reversals = 4 if demo else max(6, int(freq_min * self.window_size * 2 * 0.75))
        min_samples = 6 if demo else 12
        min_span = 0.4 if demo else (self.window_size * 0.5)

        oscillating_parts = 0
        max_reversals = 0
        wrist_tremors = 0

        for part, hist in self.history.items():
            if len(hist) < min_samples:
                continue

            span_t = hist[-1][0] - hist[0][0]
            if span_t < min_span:
                continue

            xs = [item[1] for item in hist]
            ys = [item[2] for item in hist]

            # 1. Kiểm tra co giật biên độ chuẩn (Hysteresis = SEIZURE_HYSTERESIS * L)
            rev_x, amp_x = self._count_hysteresis_reversals(xs, hyst_norm)
            rev_y, amp_y = self._count_hysteresis_reversals(ys, hyst_norm)
            rev = max(rev_x, rev_y)
            amp = max(amp_x, amp_y)

            if rev >= min_reversals and amp >= hyst_norm * (1.0 if demo else 1.2):
                oscillating_parts += 1
                max_reversals = max(max_reversals, rev)

            # 2. Kiểm tra rung giật cổ tay tinh (TIA / Ataxia) khi ngồi/đứng
            if not is_lying and 'wrist' in part:
                fine_hyst = max((0.008 if demo else 0.012) * L, 0.003)
                f_rev_x, f_amp_x = self._count_hysteresis_reversals(xs, fine_hyst)
                f_rev_y, f_amp_y = self._count_hysteresis_reversals(ys, fine_hyst)
                f_rev = max(f_rev_x, f_rev_y)
                spatial_spread = math.hypot(max(xs) - min(xs), max(ys) - min(ys))

                req_f_rev = 4 if demo else int(min_reversals * 1.25)
                max_spread = (0.45 if demo else 0.30) * L
                # Rung tại chỗ tần số cao nhưng không vung tay quá rộng (loại trừ vẫy tay / tập thể dục)
                if f_rev >= req_f_rev and (fine_hyst * 1.2 <= spatial_spread <= max_spread):
                    wrist_tremors += 1

        # --- Đánh giá Logic 1: Co giật toàn thân (khi NẰM hoặc gục, hoặc bất kỳ tư thế nào ở DEMO_MODE) ---
        require_low = getattr(config, 'SEIZURE_REQUIRE_LOW_POSTURE', True)
        seizure_cond = (is_lying or not require_low) and (oscillating_parts >= getattr(config, 'SEIZURE_MIN_BODY_PARTS', 2))

        if seizure_cond:
            if self.seizure_active_since is None:
                self.seizure_active_since = now
            seizure_dur = now - self.seizure_active_since
            min_dur = getattr(config, 'SEIZURE_MIN_DURATION', 1.2)
            repeat_iv = getattr(config, 'SEIZURE_REPEAT_INTERVAL', 10.0)

            if seizure_dur >= min_dur and (
                self.last_seizure_emit is None or (now - self.last_seizure_emit) >= min(3.0, repeat_iv)
            ):
                self.last_seizure_emit = now
                base_conf = min(0.95, max_reversals / max(1.0, min_reversals * 1.4))
                min_parts = getattr(config, 'SEIZURE_MIN_BODY_PARTS', 2)
                extra_boost = (oscillating_parts - min_parts) * 0.08
                confidence = min(0.99, max(0.84 if demo else 0.75, base_conf + extra_boost))

                return DetectionEvent(
                    event_type='seizure',
                    confidence=confidence,
                    severity='critical' if confidence >= 0.82 else 'high',
                    timestamp=now,
                    description=f"Phát hiện co giật toàn thân ({oscillating_parts} bộ phận dao động mạnh, {max_reversals} lần đảo chiều)."
                )
        else:
            self.seizure_active_since = None

        # --- Đánh giá Logic 2: TIA / Rối loạn vận động (khi ĐỨNG / NGỒI) ---
        if not is_lying and wrist_tremors > 0:
            if self.tia_active_since is None:
                self.tia_active_since = now
            tia_req_dur = 0.4 if demo else 1.0
            if (now - self.tia_active_since) >= tia_req_dur and (
                self.last_tia_emit is None or (now - self.last_tia_emit) >= (3.0 if demo else 5.0)
            ):
                self.last_tia_emit = now
                return DetectionEvent(
                    event_type='tia_ataxia',
                    confidence=0.85,
                    severity='high',
                    timestamp=now,
                    description="Cảnh báo Tiền Đột Quỵ (TIA): Phát hiện cổ tay rung giật mất kiểm soát tại chỗ."
                )
        else:
            self.tia_active_since = None

        return None

    @staticmethod
    def _count_hysteresis_reversals(values: list, hysteresis: float) -> tuple:
        """
        Đếm số lần đảo chiều thực sự bằng thuật toán Peak-Valley với ngưỡng trễ (hysteresis).
        Chỉ ghi nhận đảo chiều khi tín hiệu đi ngược lại ít nhất một khoảng `hysteresis`
        so với đỉnh/đáy cực trị gần nhất → triệt tiêu hoàn toàn nhiễu rung 1-2 pixel của camera.
        """
        if len(values) < 3 or hysteresis <= 0:
            return 0, 0.0

        val_min = min(values)
        val_max = max(values)
        amplitude = val_max - val_min
        if amplitude < hysteresis:
            return 0, amplitude

        reversals = 0
        direction = 0  # 1: đang lên, -1: đang xuống, 0: chưa xác định
        anchor = values[0]

        for v in values[1:]:
            if direction == 0:
                if v - anchor >= hysteresis:
                    direction = 1
                    anchor = v
                elif anchor - v >= hysteresis:
                    direction = -1
                    anchor = v
            elif direction == 1:
                if v > anchor:
                    anchor = v
                elif anchor - v >= hysteresis:
                    reversals += 1
                    direction = -1
                    anchor = v
            else:  # direction == -1
                if v < anchor:
                    anchor = v
                elif v - anchor >= hysteresis:
                    reversals += 1
                    direction = 1
                    anchor = v

        return reversals, amplitude
