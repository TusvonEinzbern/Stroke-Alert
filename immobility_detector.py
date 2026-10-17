import time
import math
import logging
import numpy as np
from typing import Optional, List, Tuple

from models import PoseData, DetectionEvent
import config

logger = logging.getLogger('immobility')


class ImmobilityDetector:
    """
    Phát hiện bất động: người nằm yên trên sàn trong khoảng thời gian dài.
    - So sánh độ dịch chuyển trung bình của các điểm mốc nhìn thấy so với TƯ THẾ MỎ NEO (anchor)
      khi bắt đầu nằm (chuẩn hóa theo chiều dài cơ thể L) → độc lập với FPS và khoảng cách camera.
    - Chỉ phát sự kiện khi chuyển mức độ nghiêm trọng (low → medium → high → critical)
      hoặc nhắc lại định kỳ để tránh spam.
    """
    def __init__(self):
        self.immobility_start_time = 0.0
        self.is_tracking = False
        self.anchor_keypoints: Optional[List[Tuple[float, float]]] = None
        self.last_emitted_severity: Optional[str] = None
        self.last_emit_time = 0.0
        self.non_lying_since = 0.0

    def reset(self):
        self.immobility_start_time = 0.0
        self.is_tracking = False
        self.anchor_keypoints = None
        self.last_emitted_severity = None
        self.last_emit_time = 0.0
        self.non_lying_since = 0.0

    def update(self, pose_data: PoseData, frame: np.ndarray = None) -> Optional[DetectionEvent]:
        if not pose_data or not pose_data.is_detected:
            return None

        now = pose_data.timestamp if pose_data.timestamp > 0 else time.time()
        is_lying = self._is_on_floor(pose_data)

        # Chỉ theo dõi bất động khi người đang ở tư thế NẰM/GỤC (tránh báo giả khi ngồi làm việc)
        if not is_lying:
            if self.is_tracking:
                if self.non_lying_since == 0.0:
                    self.non_lying_since = now
                elif (now - self.non_lying_since) >= 0.8:
                    logger.info("Người đã rời tư thế nằm -> Reset bộ đếm bất động.")
                    self.reset()
            return None

        self.non_lying_since = 0.0

        # Bắt đầu theo dõi mới -> đặt mỏ neo (anchor)
        if not self.is_tracking or self.anchor_keypoints is None:
            self.is_tracking = True
            self.immobility_start_time = now
            self.anchor_keypoints = pose_data.all_keypoints()
            self.last_emitted_severity = None
            return None

        # Độ dịch chuyển trung bình so với mỏ neo (tính theo đơn vị L)
        displacement_L = self._calculate_anchor_displacement(pose_data)
        threshold_L = getattr(config, 'IMMOBILITY_MOVEMENT_THRESHOLD', 0.08)

        if displacement_L >= threshold_L:
            # Có cử động rõ rệt -> cập nhật lại mỏ neo và thời gian bắt đầu
            self.immobility_start_time = now
            self.anchor_keypoints = pose_data.all_keypoints()
            self.last_emitted_severity = None
            return None

        # Đang nằm bất động -> tính thời lượng
        duration = now - self.immobility_start_time
        min_timeout = config.IMMOBILITY_SEVERITY_STEPS[0][0] if config.IMMOBILITY_SEVERITY_STEPS else config.IMMOBILITY_TIMEOUT

        if duration < min_timeout:
            return None

        # Xác định mức độ nghiêm trọng theo bậc thang thời gian
        severity = 'low'
        for step_duration, step_severity in config.IMMOBILITY_SEVERITY_STEPS:
            if duration >= step_duration:
                severity = step_severity

        # Chỉ phát sự kiện khi tăng bậc nghiêm trọng hoặc nhắc lại mỗi 5 giây ở mức cao
        should_emit = (
            severity != self.last_emitted_severity or
            (severity in ('high', 'critical') and (now - self.last_emit_time) >= 5.0)
        )
        if not should_emit:
            return None

        self.last_emitted_severity = severity
        self.last_emit_time = now

        max_step = config.IMMOBILITY_SEVERITY_STEPS[-1][0] if config.IMMOBILITY_SEVERITY_STEPS else 15.0
        base_conf = 0.60 + 0.35 * min(1.0, duration / max(max_step, 1.0))
        confidence = min(0.98, base_conf)

        prefix = "CẢNH BÁO ĐỘT QUỴ: " if severity in ('high', 'critical') else "Cảnh báo bất động: "
        return DetectionEvent(
            event_type='immobility',
            confidence=confidence,
            severity=severity,
            timestamp=now,
            description=f"{prefix}Nằm bất động trên sàn suốt {int(duration)} giây (độ lệch: {displacement_L:.3f} L)."
        )

    def _calculate_anchor_displacement(self, current: PoseData) -> float:
        """
        Tính độ dịch chuyển trung bình (chuẩn hóa theo L) của các điểm mốc so với vị trí mỏ neo.
        """
        if not self.anchor_keypoints:
            return 0.0

        L = max(current.body_length, 0.15)
        curr_kp = current.all_keypoints()
        dists = []
        for pt1, pt2 in zip(curr_kp, self.anchor_keypoints):
            dists.append(math.hypot(pt1[0] - pt2[0], pt1[1] - pt2[1]) / L)

        return float(np.mean(dists)) if dists else 0.0

    def _is_on_floor(self, pose_data: PoseData) -> bool:
        if pose_data.posture in ("upright", "sitting"):
            return False
        if pose_data.posture == "lying":
            return True
        return (
            pose_data.body_angle < config.LYING_ANGLE or
            pose_data.bbox_aspect > config.LYING_ASPECT_RATIO or
            (0 < pose_data.height_ratio < config.CRUMPLED_HEIGHT_RATIO)
        )
