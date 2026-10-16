import cv2
import numpy as np
import time
import json
import os
from models import PoseData
import config
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision


class EnvironmentAnalyzer:
    """
    Phân tích bối cảnh môi trường (giường, sofa, vùng an toàn tự vẽ):
    - Kiểm tra chính xác người nằm TRÊN giường/sofa (on-top margin) chứ không chặn nhầm
      trường hợp ngã xuống sàn TRƯỚC giường.
    - Nhớ vị trí giường/sofa (FURNITURE_MEMORY_SECONDS) ngay cả khi bị cơ thể người nằm che khuất.
    - Lưu trữ bền vững vùng an toàn tự vẽ vào file JSON (SAFE_ZONES_FILE).
    """
    def __init__(self):
        self.safe_zones = self._load_safe_zones()
        self.detector = None
        self.last_detection_time = 0.0
        self.last_furniture_seen_time = 0.0
        self.cached_furniture_boxes = []

        if config.FURNITURE_DETECTION_ENABLED:
            base_options = python.BaseOptions(model_asset_path=config.OBJECT_MODEL_PATH)
            options = vision.ObjectDetectorOptions(
                base_options=base_options,
                score_threshold=config.FURNITURE_DETECTION_CONFIDENCE,
                category_allowlist=list(config.FURNITURE_LABELS)
            )
            self.detector = vision.ObjectDetector.create_from_options(options)

    def _load_safe_zones(self) -> list:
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
        return list(getattr(config, 'SAFE_ZONES', []))

    def _save_safe_zones(self):
        path = getattr(config, 'SAFE_ZONES_FILE', '')
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(self.safe_zones, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def analyze(self, frame: np.ndarray, pose_data: PoseData) -> dict:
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

        if not config.ENVIRONMENT_ANALYSIS_ENABLED:
            return result

        # 1. Kiểm tra vùng an toàn do người dùng tự vẽ (Safe Zones)
        if pose_data and pose_data.is_detected:
            for zone in self.safe_zones:
                if self.is_person_in_zone(pose_data, zone):
                    result['is_in_safe_zone'] = True
                    result['suppress_alert'] = True
                    result['reason'] = 'Người nằm trong vùng an toàn (giường/sofa đã đánh dấu)'
                    return result

        # 2. Nhận diện tự động giường/sofa bằng ObjectDetector (có bộ nhớ chống che khuất)
        if config.FURNITURE_DETECTION_ENABLED and self.detector:
            now = time.time()
            if now - self.last_detection_time >= config.FURNITURE_REFRESH_SECONDS:
                detected = self.detect_furniture(frame)
                self.last_detection_time = now
                if detected:
                    self.cached_furniture_boxes = detected
                    self.last_furniture_seen_time = now
                elif (now - self.last_furniture_seen_time) > getattr(config, 'FURNITURE_MEMORY_SECONDS', 600.0):
                    self.cached_furniture_boxes = []

            if self.cached_furniture_boxes:
                result['detected_objects'].extend(['furniture'] * len(self.cached_furniture_boxes))

                if pose_data and pose_data.is_detected:
                    tx, ty = pose_data.torso_center
                    hx, hy = pose_data.hip_center
                    margin = getattr(config, 'FURNITURE_ON_TOP_MARGIN', 0.10)

                    for (nx, ny, nw, nh) in self.cached_furniture_boxes:
                        bottom_limit = (ny + nh) - (nh * margin * 0.5)
                        # Cả thân và hông phải nằm trọn trong khung giường và không tụt xuống sàn trước giường
                        if (nx <= tx <= nx + nw) and (ny <= ty <= bottom_limit) and (hy <= ny + nh):
                            result['is_near_bed'] = True
                            result['suppress_alert'] = True
                            result['reason'] = 'Phát hiện đang nằm trên giường/sofa'
                            break

        return result

    def set_safe_zones(self, zones: list):
        """Thiết lập và lưu trữ các vùng an toàn."""
        self.safe_zones = zones
        config.SAFE_ZONES = zones
        self._save_safe_zones()

    def detect_furniture(self, frame: np.ndarray) -> list:
        """
        Phát hiện vùng giường ngủ / sofa trong khung hình dùng MediaPipe ObjectDetector.
        Trả về list bounding box chuẩn hóa [x, y, w, h].
        """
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
        """Kiểm tra xem trung tâm thân và hông người có nằm trong vùng an toàn không."""
        tx, ty = pose_data.torso_center
        hx, hy = pose_data.hip_center
        x1, y1 = zone.get('x1', 0.0), zone.get('y1', 0.0)
        x2, y2 = zone.get('x2', 1.0), zone.get('y2', 1.0)
        torso_in = (x1 <= tx <= x2) and (y1 <= ty <= y2)
        hip_in = (x1 <= hx <= x2) and (y1 <= hy <= y2)
        return torso_in and hip_in

    def close(self):
        if self.detector:
            self.detector.close()
