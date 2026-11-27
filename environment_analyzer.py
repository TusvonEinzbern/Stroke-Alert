import cv2
import numpy as np
import time
import json
import os
import threading
import logging
from typing import Optional
from models import PoseData
import config
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

logger = logging.getLogger(__name__)


class EnvironmentAnalyzer:
    """
    Phân tích bối cảnh môi trường (giường, sofa, vùng an toàn tự vẽ):
    - Kiểm tra cả thân và hông nằm TRÊN giường/sofa (on-top margin) chứ không chặn nhầm
      trường hợp ngã xuống sàn TRƯỚC giường.
    - Nhận diện đồ nội thất chạy bất đồng bộ ở luồng nền để không làm tụt FPS.
    - Lưu trữ bền vững vùng an toàn tự vẽ vào file JSON (SAFE_ZONES_FILE).
    """
    def __init__(self):
        self.safe_zones = self._load_safe_zones()
        self.detector = None
        self.last_detection_time: Optional[float] = None
        self.last_furniture_seen_time: Optional[float] = None
        self.cached_furniture_boxes = []
        self._bg_lock = threading.Lock()
        self._detector_lock = threading.Lock()
        self._close_lock = threading.RLock()
        self._bg_busy = False
        self._bg_thread: Optional[threading.Thread] = None
        self._closed = False

        if config.FURNITURE_DETECTION_ENABLED:
            base_options = python.BaseOptions(model_asset_path=config.OBJECT_MODEL_PATH)
            options = vision.ObjectDetectorOptions(
                base_options=base_options,
                score_threshold=config.FURNITURE_DETECTION_CONFIDENCE,
                category_allowlist=list(config.FURNITURE_LABELS)
            )
            self.detector = vision.ObjectDetector.create_from_options(options)

    def _load_safe_zones(self) -> list:
        existing = getattr(config, 'SAFE_ZONES', None)
        if existing:
            return list(existing)
        path = getattr(config, 'SAFE_ZONES_FILE', '')
        if path and os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        config.SAFE_ZONES = data
                        return data
            except Exception:
                pass
        return []

    def _save_safe_zones(self):
        path = getattr(config, 'SAFE_ZONES_FILE', '')
        if not path:
            return
        try:
            parent = os.path.dirname(os.path.abspath(path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(self.safe_zones, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def clear_furniture_cache(self):
        with self._bg_lock:
            self.cached_furniture_boxes = []
            self.last_detection_time = None
            self.last_furniture_seen_time = None

    def _run_furniture_worker(self, frame_copy: np.ndarray, run_time: float):
        try:
            if self._closed:
                return
            detected = self.detect_furniture(frame_copy)
            with self._bg_lock:
                self.last_detection_time = run_time
                if detected:
                    self.cached_furniture_boxes = detected
                    self.last_furniture_seen_time = run_time
                elif (
                    self.last_furniture_seen_time is not None
                    and (run_time - self.last_furniture_seen_time) > getattr(config, 'FURNITURE_MEMORY_SECONDS', 600.0)
                ):
                    self.cached_furniture_boxes = []
        except Exception as e:
            logger.debug(f"Furniture detection error: {e}")
        finally:
            with self._bg_lock:
                self._bg_busy = False

    def analyze(self, frame: np.ndarray, pose_data: PoseData, timestamp: Optional[float] = None) -> dict:
        """
        Phân tích khung hình để xác định người có đang nằm nghỉ trên giường/sofa hoặc vùng an toàn không.
        """
        result = {
            'is_near_bed': False,
            'is_in_safe_zone': False,
            'detected_objects': [],
            'suppress_alert': False,
            'reason': ''
        }

        if self._closed or not config.ENVIRONMENT_ANALYSIS_ENABLED:
            return result

        # 1. Kiểm tra vùng an toàn do người dùng tự vẽ (Safe Zones)
        if pose_data and pose_data.is_detected:
            for zone in list(self.safe_zones):
                if self.is_person_in_zone(pose_data, zone):
                    result['is_in_safe_zone'] = True
                    result['suppress_alert'] = True
                    result['reason'] = 'Người nằm trong vùng an toàn (giường/sofa đã đánh dấu)'
                    return result

        # 2. Nhận diện tự động giường/sofa bất đồng bộ bằng ObjectDetector
        if config.FURNITURE_DETECTION_ENABLED and self.detector and not self._closed:
            now = float(timestamp) if timestamp is not None else time.time()
            with self._bg_lock:
                should_trigger = (
                    (not self._closed)
                    and (self.detector is not None)
                    and (not self._bg_busy)
                    and (
                        self.last_detection_time is None
                        or (now - self.last_detection_time >= config.FURNITURE_REFRESH_SECONDS)
                    )
                )
                if should_trigger and frame is not None:
                    self._bg_busy = True
                    t = threading.Thread(
                        target=self._run_furniture_worker,
                        args=(frame.copy(), now),
                        daemon=True
                    )
                    self._bg_thread = t
                    t.start()
                boxes = list(self.cached_furniture_boxes)

            if boxes:
                result['detected_objects'].extend(['furniture'] * len(boxes))

                if pose_data and pose_data.is_detected:
                    vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
                    hips_visible = (
                        pose_data.is_visible('left_hip', vis_th) or
                        pose_data.is_visible('right_hip', vis_th)
                    )
                    tx, ty = pose_data.torso_center
                    hx, hy = pose_data.hip_center
                    margin = getattr(config, 'FURNITURE_ON_TOP_MARGIN', 0.10)

                    for (nx, ny, nw, nh) in boxes:
                        bottom_limit = (ny + nh) - (nh * margin)
                        torso_ok = (nx <= tx <= nx + nw) and (ny <= ty <= bottom_limit)
                        hip_ok = True if not hips_visible else ((nx <= hx <= nx + nw) and (hy <= ny + nh))
                        if torso_ok and hip_ok:
                            result['is_near_bed'] = True
                            result['suppress_alert'] = True
                            result['reason'] = 'Phát hiện đang nằm trên giường/sofa'
                            break

        return result

    def set_safe_zones(self, zones: list):
        """Thiết lập và lưu trữ các vùng an toàn."""
        self.safe_zones = list(zones)
        config.SAFE_ZONES = list(zones)
        self._save_safe_zones()

    def detect_furniture(self, frame: np.ndarray) -> list:
        """
        Phát hiện vùng giường ngủ / sofa trong khung hình dùng MediaPipe ObjectDetector.
        Trả về list bounding box chuẩn hóa [x, y, w, h].
        """
        with self._detector_lock:
            if self.detector is None or self._closed:
                return []
            image_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_rgb)
            detection_result = self.detector.detect(mp_image)

        h_frame, w_frame = frame.shape[:2]
        furniture_regions = []

        for detection in detection_result.detections:
            bbox = detection.bounding_box
            nx = bbox.origin_x / w_frame
            ny = bbox.origin_y / h_frame
            nw = bbox.width / w_frame
            nh = bbox.height / h_frame
            furniture_regions.append((nx, ny, nw, nh))

        return furniture_regions

    def is_person_in_zone(self, pose_data: PoseData, zone: dict) -> bool:
        """Kiểm tra xem trung tâm thân (và hông nếu nhìn thấy) có nằm trong vùng an toàn không."""
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        hips_visible = (
            pose_data.is_visible('left_hip', vis_th) or
            pose_data.is_visible('right_hip', vis_th)
        )
        tx, ty = pose_data.torso_center
        hx, hy = pose_data.hip_center
        x1, y1 = zone.get('x1', 0.0), zone.get('y1', 0.0)
        x2, y2 = zone.get('x2', 1.0), zone.get('y2', 1.0)
        torso_in = (x1 <= tx <= x2) and (y1 <= ty <= y2)
        if not hips_visible:
            return torso_in
        hip_in = (x1 <= hx <= x2) and (y1 <= hy <= y2)
        return torso_in and hip_in

    def close(self):
        with self._close_lock:
            with self._bg_lock:
                if self._closed and self.detector is None and self._bg_thread is None:
                    return
                self._closed = True
                t = self._bg_thread
            if t is not None and t.is_alive() and threading.current_thread() is not t:
                t.join(timeout=5.0)
            with self._bg_lock:
                if self._bg_thread is t and (t is None or not t.is_alive()):
                    self._bg_thread = None
            with self._detector_lock:
                if self.detector is not None:
                    try:
                        self.detector.close()
                    except Exception:
                        pass
                    self.detector = None
