import time
import math
import logging
import numpy as np
from typing import Optional, Dict, Tuple

from models import PoseData, DetectionEvent
import config

logger = logging.getLogger('immobility')

TRACKED_KEYPOINTS = (
    'nose',
    'left_shoulder', 'right_shoulder',
    'left_elbow', 'right_elbow',
    'left_wrist', 'right_wrist',
    'left_hip', 'right_hip',
    'left_knee', 'right_knee',
    'left_ankle', 'right_ankle',
)


class ImmobilityDetector:
    """
    Phát hiện bất động: người nằm yên trên sàn trong khoảng thời gian dài.
    - Chỉ so sánh các điểm mốc thực sự nhìn thấy (visibility >= MIN_LANDMARK_VISIBILITY) với tư thế mỏ neo,
      bù tỷ lệ khung hình để độc lập với camera 4:3 hoặc 16:9.
    - Tạm dừng khi khuất thoáng qua và reset khi mất dấu > 4s để tránh nhảy vọt lên mức critical.
    """
    def __init__(self):
        self.immobility_start_time: Optional[float] = None
        self.is_tracking = False
        self.anchor_keypoints: Optional[Dict[str, Tuple[float, float]]] = None
        self.last_emitted_severity: Optional[str] = None
        self.last_emit_time: Optional[float] = None
        self.non_lying_since: Optional[float] = None
        self.lost_since: Optional[float] = None

    def reset(self):
        self.immobility_start_time = None
        self.is_tracking = False
        self.anchor_keypoints = None
        self.last_emitted_severity = None
        self.last_emit_time = None
        self.non_lying_since = None
        self.lost_since = None

    def _extract_visible_keypoints(self, pose_data: PoseData) -> Dict[str, Tuple[float, float]]:
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        pts = {
            name: getattr(pose_data, name)
            for name in TRACKED_KEYPOINTS
            if pose_data.is_visible(name, vis_th)
        }
        if not pts:
            pts['torso_center'] = pose_data.torso_center
        return pts

    def update(self, pose_data: PoseData, frame: np.ndarray = None, timestamp: Optional[float] = None) -> Optional[DetectionEvent]:
        if timestamp is not None:
            now = float(timestamp)
        elif pose_data is not None and pose_data.timestamp is not None:
            now = float(pose_data.timestamp)
        else:
            now = time.time()

        if not pose_data or not pose_data.is_detected:
            if self.is_tracking:
                if self.lost_since is None:
                    self.lost_since = now
                elif (now - self.lost_since) >= 4.0:
                    self.reset()
            return None

        if self.lost_since is not None:
            if self.immobility_start_time is not None:
                self.immobility_start_time += (now - self.lost_since)
            self.lost_since = None

        is_lying = self._is_on_floor(pose_data)

        # Chỉ theo dõi bất động khi người đang ở tư thế NẰM/GỤC (tránh báo giả khi ngồi làm việc)
        if not is_lying:
            if self.is_tracking:
                if self.non_lying_since is None:
                    self.non_lying_since = now
                elif (now - self.non_lying_since) >= 0.8:
                    logger.info("Người đã rời tư thế nằm -> Reset bộ đếm bất động.")
                    self.reset()
            return None

        self.non_lying_since = None

        # Bắt đầu theo dõi mới -> đặt mỏ neo (anchor)
        if not self.is_tracking or self.anchor_keypoints is None or self.immobility_start_time is None:
            self.is_tracking = True
            self.immobility_start_time = now
            self.anchor_keypoints = self._extract_visible_keypoints(pose_data)
            self.last_emitted_severity = None
            return None

        # Độ dịch chuyển trung bình so với mỏ neo (tính theo đơn vị L)
        displacement_L = self._calculate_anchor_displacement(pose_data)
        threshold_L = getattr(config, 'IMMOBILITY_MOVEMENT_THRESHOLD', 0.08)

        if displacement_L >= threshold_L:
            # Có cử động rõ rệt -> cập nhật lại mỏ neo và thời gian bắt đầu
            self.immobility_start_time = now
            self.anchor_keypoints = self._extract_visible_keypoints(pose_data)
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
            (severity in ('high', 'critical') and (self.last_emit_time is None or (now - self.last_emit_time) >= 5.0))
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
        Tính độ dịch chuyển trung bình (chuẩn hóa theo L) trên các điểm mốc CÙNG NHÌN THẤY.
        """
        if not self.anchor_keypoints:
            return 0.0

        L = max(current.body_length, 0.15)
        aspect = getattr(current, 'frame_aspect', 1.0) or 1.0
        curr_visible = self._extract_visible_keypoints(current)

        dists = []
        for name, pt_anchor in self.anchor_keypoints.items():
            if name in curr_visible:
                pt_curr = curr_visible[name]
                dists.append(math.hypot((pt_curr[0] - pt_anchor[0]) * aspect, pt_curr[1] - pt_anchor[1]) / L)

        if len(dists) >= 2:
            return float(np.mean(dists))

        # Fallback: thử so sánh torso_center / nose nếu ít điểm chung
        fallback_dists = list(dists)
        if 'torso_center' in self.anchor_keypoints:
            pt_a = self.anchor_keypoints['torso_center']
            pt_c = current.torso_center
            fallback_dists.append(math.hypot((pt_c[0] - pt_a[0]) * aspect, pt_c[1] - pt_a[1]) / L)
        if fallback_dists:
            return float(np.mean(fallback_dists))

        # Không có điểm chung để so sánh -> ép đặt lại mỏ neo
        return getattr(config, 'IMMOBILITY_MOVEMENT_THRESHOLD', 0.08)

    def _is_on_floor(self, pose_data: PoseData) -> bool:
        return pose_data.posture == "lying"
