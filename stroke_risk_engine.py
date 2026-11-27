import time
import collections
import threading
import cv2
import os
import numpy as np
import logging
from typing import Optional

from pose_estimator import PoseEstimator
from fall_detector import FallDetector
from immobility_detector import ImmobilityDetector
from environment_analyzer import EnvironmentAnalyzer
from alert_manager import AlertManager
from models import PoseData, DetectionEvent, AlertInfo, SystemStatus
import config
import database

logger = logging.getLogger(__name__)

SEVERITY_RANK = {'normal': 0, 'low': 1, 'medium': 2, 'high': 3, 'critical': 4}
RANK_TO_SEVERITY = {0: 'normal', 1: 'low', 2: 'medium', 3: 'high', 4: 'critical'}


class StrokeRiskEngine:
    """
    Hệ thống điều phối chính, tập trung vào phân tích chuyển động té ngã và bất động để cảnh báo đột quỵ:
    - Tích hợp FallDetector (phân tích vận tốc rơi và tư thế ngã đột ngột)
    - Tích hợp ImmobilityDetector (phân tích nằm bất động kéo dài trên sàn)
    - Tích hợp Post-Fall Escalation (tự động nâng cấp mức nguy hiểm cảnh báo đột quỵ nếu bất động sau khi ngã)
    - Tích hợp Risk Hold Latch (giữ mức cảnh báo trên giao diện trong RISK_HOLD_SECONDS để tránh nhấp nháy)
    - Tích hợp cử chỉ SOS / Hủy cảnh báo (giơ 2 tay qua đầu hoặc tự đứng dậy vững vàng)
    - Vẽ trạng thái trực quan (bao gồm cả trường hợp ngã khuất khung hình camera)
    - Lưu ý: NeurologicalDetector / SeizureDetector là các module tùy chọn, đứng độc lập
      (không gắn mặc định vào StrokeRiskEngine).
    """
    def __init__(self):
        self._lock = threading.RLock()
        self.pose_estimator = PoseEstimator()
        self.fall_detector = FallDetector()
        self.immobility_detector = ImmobilityDetector()
        self.environment_analyzer = EnvironmentAnalyzer()
        self.alert_manager = AlertManager()

        self.status = SystemStatus(is_running=True)
        self.status.event_history = list(reversed(database.get_recent_events(limit=50)))
        self.frame_count = 0
        self.start_time: Optional[float] = None
        self.latest_frame = None
        self.recent_frame_times = []

        # Trạng thái bộ nhớ rủi ro & hậu té ngã
        self.last_fall_time: Optional[float] = None
        self.held_risk_level = 'normal'
        self.held_risk_until: Optional[float] = None
        self.held_events = []
        self.hands_up_since: Optional[float] = None
        self.upright_since: Optional[float] = None
        self.pending_demo_event = None
        self._pending_demo_has_ts = False
        self.last_db_log = {}

        # Blackbox: lưu (timestamp, frame) và quản lý vòng đời luồng ghi MP4
        self.frame_buffer = collections.deque(maxlen=150)
        self.last_record_time: Optional[float] = None
        self._shutting_down = False
        self._shutdown_lock = threading.RLock()
        self._shutdown_done = threading.Event()
        self._shutdown_in_progress = False
        self._bb_lock = threading.Lock()
        self._blackbox_threads = set()
        self._active_writers = set()
        self._blackbox_seq = 0
        records_dir = os.path.join(config.BASE_DIR, 'static', 'records')
        os.makedirs(records_dir, exist_ok=True)

    def trigger_demo_event(self, event_type: str, timestamp: Optional[float] = None):
        """Kích hoạt nhanh sự kiện mô phỏng té ngã / bất động phục vụ trình diễn & lấy số liệu báo cáo."""
        with self._lock:
            if self._shutting_down:
                return
            now = float(timestamp) if timestamp is not None else time.time()
            if event_type == 'reset':
                self.held_risk_level = 'normal'
                self.held_risk_until = None
                self.held_events = []
                self.last_fall_time = None
                self.hands_up_since = None
                self.upright_since = None
                self.fall_detector.reset()
                self.immobility_detector.reset()
                self.pending_demo_event = None
                self._pending_demo_has_ts = False
                self.status.current_risk_level = 'normal'
                self.status.active_events = []
                return

            presets = {
                'fall': ('fall', 0.94, 'critical', 'CẢNH BÁO ĐỘT QUỴ: Phát hiện té ngã đột ngột! Vận tốc rơi: 1.65 L/s, Góc thân: 24.5° [Demo]'),
                'immobility': ('immobility', 0.91, 'critical', 'CẢNH BÁO ĐỘT QUỴ: Nằm bất động trên sàn suốt 15 giây sau ngã (độ lệch: 0.012 L) [Demo]'),
            }
            if event_type in presets:
                ev_type, conf, sev, desc = presets[event_type]
                self._pending_demo_has_ts = (timestamp is not None)
                self.pending_demo_event = DetectionEvent(
                    event_type=ev_type,
                    confidence=conf,
                    severity=sev,
                    timestamp=now,
                    description=desc
                )

    def _build_shutdown_result(self, frame: Optional[np.ndarray], timestamp: Optional[float]) -> dict:
        now = float(timestamp) if timestamp is not None else time.time()
        if frame is not None and hasattr(frame, 'shape') and len(frame.shape) >= 2:
            h, w = frame.shape[:2]
            aspect = (w / float(h)) if h > 0 else 1.0
            annotated_frame = np.zeros_like(frame) if getattr(config, 'PRIVACY_MODE', False) else frame.copy()
        else:
            aspect = 1.0
            annotated_frame = None
        return {
            'pose_data': PoseData(timestamp=now, frame_aspect=aspect, is_detected=False, posture='unknown'),
            'events': [],
            'risk_level': 'normal',
            'alert_sent': False,
            'annotated_frame': annotated_frame,
            'status': self.status,
        }

    def process_frame(self, frame: np.ndarray, timestamp: Optional[float] = None) -> dict:
        """Xử lý một frame ảnh qua pipeline phân tích chuyển động ngã và bất động."""
        if self._shutting_down:
            return self._build_shutdown_result(frame, timestamp)
        with self._lock:
            if self._shutting_down:
                return self._build_shutdown_result(frame, timestamp)
            self.frame_count += 1
            current_time = float(timestamp) if timestamp is not None else time.time()
            if self.start_time is None:
                self.start_time = current_time
            self.status.uptime_seconds = max(0.0, current_time - self.start_time)

            # Tính toán FPS thời gian thực theo cửa sổ 15 frame gần nhất
            self.recent_frame_times.append(current_time)
            if len(self.recent_frame_times) > 15:
                self.recent_frame_times.pop(0)

            if len(self.recent_frame_times) >= 2:
                elapsed = self.recent_frame_times[-1] - self.recent_frame_times[0]
                if elapsed > 0:
                    self.status.fps = round((len(self.recent_frame_times) - 1) / elapsed, 1)

            annotated_frame = frame.copy()
            if getattr(config, 'PRIVACY_MODE', False):
                annotated_frame = np.zeros_like(annotated_frame)

            # 1. Trích xuất tư thế cơ thể
            pose_data = self.pose_estimator.process_frame(frame, timestamp=current_time)
            self.status.person_detected = pose_data is not None and getattr(pose_data, 'is_detected', False)

            if self.status.person_detected:
                annotated_frame = self.pose_estimator.draw_landmarks(annotated_frame, pose_data)

            # Lưu vào blackbox buffer (tôn trọng Privacy Mode: chỉ lưu khung xương khi đang bật riêng tư)
            bb_frame = annotated_frame.copy() if getattr(config, 'PRIVACY_MODE', False) else frame.copy()
            self.frame_buffer.append((current_time, bb_frame))

            # 2a. Chạy các module phân tích chuyển động ngã và bất động
            fall_event = self.fall_detector.update(pose_data, frame, timestamp=current_time)
            immobility_event = self.immobility_detector.update(pose_data, frame, timestamp=current_time)

            raw_events = [e for e in (fall_event, immobility_event) if e is not None]
            if self.pending_demo_event is not None:
                if not self._pending_demo_has_ts:
                    self.pending_demo_event.timestamp = current_time
                raw_events.append(self.pending_demo_event)
                self.pending_demo_event = None
                self._pending_demo_has_ts = False

            # 2b. Kiểm tra cử chỉ hủy cảnh báo ("Tôi ổn" hoặc đứng dậy ở mức chưa critical)
            if self.status.person_detected and self._check_cancel_or_recovery(pose_data, current_time):
                self.held_risk_level = 'normal'
                self.held_risk_until = None
                self.held_events = []
                self.last_fall_time = None
                self.hands_up_since = None
                self.upright_since = None
                raw_events = []

            # 2c. Phân tích môi trường (chặn báo giả khi nằm nghỉ trên giường/sofa, trừ khi bật DEMO_MODE)
            demo_mode = getattr(config, 'DEMO_MODE', False)
            env_result = (
                self.environment_analyzer.analyze(frame, pose_data, timestamp=current_time)
                if (self.status.person_detected and not demo_mode)
                else {}
            )

            filtered_events = []
            for event in raw_events:
                if env_result.get('suppress_alert', False) and event.event_type in ('fall', 'immobility'):
                    event.suppressed = True
                    event.suppression_reason = env_result.get('reason', 'Đã chặn do nằm trong vùng an toàn')

                if not event.suppressed and event.confidence >= config.CONFIDENCE_THRESHOLD:
                    filtered_events.append(event)

            events = filtered_events

            # 2d. Post-Fall Escalation: Nếu vừa ngã trong vòng 5 phút mà nằm bất động -> nâng cấp cảnh báo đột quỵ
            for event in events:
                if event.event_type == 'fall':
                    self.last_fall_time = current_time
                elif event.event_type == 'immobility' and self.last_fall_time is not None:
                    if (current_time - self.last_fall_time) <= getattr(config, 'POST_FALL_ESCALATION_WINDOW', 300.0):
                        new_rank = min(4, SEVERITY_RANK.get(event.severity, 1) + 1)
                        event.severity = RANK_TO_SEVERITY[new_rank]
                        event.confidence = min(0.99, event.confidence + 0.15)
                        event.description += " (Nguy cơ Đột Quỵ Cao: Bất động sau cú ngã!)"

            # 2e. Multi-signal boost (tăng độ tin cậy nếu phát hiện cả ngã và bất động cùng lúc)
            if len(events) >= 2:
                for event in events:
                    event.confidence = min(1.0, event.confidence + config.MULTI_SIGNAL_BOOST)

            # 2f. Đánh giá mức độ rủi ro và giữ trạng thái (Risk Hold Latch)
            instant_risk = self._assess_risk(events)
            hold_sec = getattr(config, 'RISK_HOLD_SECONDS', 15.0)

            if SEVERITY_RANK[instant_risk] > 0:
                if (
                    SEVERITY_RANK[instant_risk] >= SEVERITY_RANK[self.held_risk_level]
                    or self.held_risk_until is None
                    or current_time >= self.held_risk_until
                ):
                    self.held_risk_level = instant_risk
                    self.held_risk_until = current_time + hold_sec
                    self.held_events = events
            elif self.held_risk_until is None or current_time >= self.held_risk_until:
                self.held_risk_level = 'normal'
                self.held_events = []

            risk_level = self.held_risk_level
            display_events = events if events else self.held_events

            # Cập nhật trạng thái hệ thống
            self.status.current_risk_level = risk_level
            self.status.active_events = display_events

            alert_sent = False
            db_cooldown = 1.5 if demo_mode else 3.0
            for event in events:
                ev_rank = SEVERITY_RANK.get(event.severity, 0)
                if event.severity in ('medium', 'high', 'critical') or demo_mode:
                    last_ts, last_rank = self.last_db_log.get(event.event_type, (None, 0))
                    if last_ts is None or (current_time - last_ts) > db_cooldown or ev_rank > last_rank:
                        database.log_event(
                            event.event_type,
                            event.severity,
                            event.confidence,
                            event.description,
                            timestamp=current_time,
                        )
                        self.last_db_log[event.event_type] = (current_time, ev_rank)
                self.status.event_history.append(event.to_dict())
                if len(self.status.event_history) > 200:
                    self.status.event_history = self.status.event_history[-100:]

            # 2g. Quyết định gửi cảnh báo khẩn cấp & ghi hình Hộp Đen
            if self._should_send_alert(events):
                highest_risk_event = max(events, key=lambda e: (SEVERITY_RANK.get(e.severity, 0), e.confidence))
                snapshot_src = annotated_frame if getattr(config, 'PRIVACY_MODE', False) else frame
                alert_info = AlertInfo(event=highest_risk_event, frame_snapshot=snapshot_src)
                if self.alert_manager.send_alert(alert_info, current_time=current_time):
                    alert_sent = True
                    self.status.total_alerts_sent += 1

                record_cooldown = 15 if demo_mode else 60
                min_frames = max(2, int(getattr(config, 'BLACKBOX_MIN_FRAMES', 5)))
                should_record = risk_level in ('high', 'critical')
                if (
                    should_record
                    and not self._shutting_down
                    and (self.last_record_time is None or (current_time - self.last_record_time) > record_cooldown)
                    and len(self.frame_buffer) >= min_frames
                ):
                    self.last_record_time = current_time
                    frames_to_save = [(ts, frm.copy()) for ts, frm in self.frame_buffer]
                    t = threading.Thread(
                        target=self._save_blackbox_record,
                        args=(frames_to_save, current_time),
                        daemon=False,
                    )
                    with self._bb_lock:
                        self._blackbox_threads.add(t)
                        t.start()

            # 3. Vẽ thông tin trạng thái lên frame
            self._draw_status_overlay(annotated_frame, risk_level, display_events, pose_data)
            self.status.last_update = current_time

            # Lưu frame mới nhất cho dashboard streaming
            self.latest_frame = annotated_frame

            return {
                'pose_data': pose_data,
                'events': display_events,
                'risk_level': risk_level,
                'alert_sent': alert_sent,
                'annotated_frame': annotated_frame,
                'status': self.status
            }

    def _check_cancel_or_recovery(self, pose_data: PoseData, now: float) -> bool:
        """
        Kiểm tra nếu người dùng giơ 2 tay cao hơn đầu khi đang ngồi/đứng (Cancel Gesture)
        hoặc tự đứng thẳng trở lại (chỉ tự hủy khi chưa lên mức critical).
        """
        if self.held_risk_level == 'normal':
            self.hands_up_since = None
            self.upright_since = None
            return False

        # 1. Cử chỉ giơ 2 tay qua đầu (không áp dụng khi đang nằm sấp/ngửa trên sàn)
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        not_lying = (pose_data.posture != 'lying') and ((pose_data.shoulder_center[1] - pose_data.nose_y) > 0.03)
        hands_up = (
            not_lying and
            pose_data.is_visible('left_wrist', vis_th) and
            pose_data.is_visible('right_wrist', vis_th) and
            pose_data.left_wrist[1] < pose_data.nose_y and
            pose_data.right_wrist[1] < pose_data.nose_y
        )
        if hands_up:
            if self.hands_up_since is None:
                self.hands_up_since = now
            elif (now - self.hands_up_since) >= getattr(config, 'CANCEL_GESTURE_SECONDS', 2.0):
                self.hands_up_since = None
                self.fall_detector.reset()
                self.immobility_detector.reset()
                return True
        else:
            self.hands_up_since = None

        # 2. Tự đứng dậy vững vàng: không tự tắt cảnh báo critical để tránh người khác vào đỡ làm tắt còi
        if self.held_risk_level != 'critical' and pose_data.posture == 'upright':
            if self.upright_since is None:
                self.upright_since = now
            elif (now - self.upright_since) >= getattr(config, 'AUTO_CANCEL_IF_UPRIGHT_SECONDS', 3.0):
                self.upright_since = None
                self.fall_detector.reset()
                self.immobility_detector.reset()
                return True
        else:
            self.upright_since = None

        return False

    def _assess_risk(self, events: list) -> str:
        """Xác định mức độ rủi ro từ danh sách các sự kiện hiện tại."""
        if not events:
            return 'normal'

        severities = [e.severity for e in events]
        if 'critical' in severities:
            return 'critical'

        if 'high' in severities:
            return 'high'

        med_count = severities.count('medium')
        low_count = severities.count('low')

        if len(events) >= 2 and (med_count > 0 or low_count > 1):
            return 'high'

        if med_count > 0:
            return 'medium'

        return 'low'

    def _should_send_alert(self, events: list) -> bool:
        """Kiểm tra có nên gửi cảnh báo ra ngoài không (tùy theo mức độ nghiêm trọng)."""
        if not events:
            return False
        return any(e.severity in ('high', 'critical') for e in events)

    def _draw_status_overlay(self, frame: np.ndarray, risk_level: str, events: list, pose_data: PoseData = None):
        """Vẽ HUD trực quan lên frame (mức độ rủi ro, tư thế, FPS, sự kiện)."""
        colors = {
            'normal': (0, 255, 0),      # Xanh lá
            'low': (0, 255, 255),       # Vàng
            'medium': (0, 165, 255),    # Cam
            'high': (0, 0, 255),        # Đỏ
            'critical': (0, 0, 255)     # Đỏ
        }
        color = colors.get(risk_level, (255, 255, 255))

        cv2.rectangle(frame, (10, 10), (235, 50), color, -1)
        text_color = (0, 0, 0) if risk_level in ('normal', 'low') else (255, 255, 255)
        cv2.putText(frame, f"Risk: {risk_level.upper()}", (20, 38),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, text_color, 2)

        if pose_data and pose_data.is_detected:
            posture_label = f"Posture: {pose_data.posture.upper()} ({pose_data.body_angle:.0f} deg)"
            cv2.putText(frame, posture_label, (14, 72),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        if getattr(config, 'DEMO_MODE', False):
            cv2.rectangle(frame, (10, 82), (245, 110), (0, 140, 255), -1)
            cv2.putText(frame, "DEMO MODE: SENSITIVE", (18, 102),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        fps_text = f"FPS: {self.status.fps:.1f}"
        (tw, _), _ = cv2.getTextSize(fps_text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
        cv2.putText(frame, fps_text, (frame.shape[1] - tw - 20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

        y_pos = frame.shape[0] - 30
        for event in events:
            event_text = f"{event.event_type.upper()} ({event.severity}): {event.confidence:.0%}"
            cv2.putText(frame, event_text, (20, y_pos),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            y_pos -= 30

    def get_status(self) -> SystemStatus:
        """Trả về trạng thái hiện tại của toàn hệ thống."""
        return self.status

    def reset(self):
        """Khởi động lại toàn bộ các bộ dò và trạng thái."""
        with self._lock:
            self.pose_estimator.reset()
            self.fall_detector.reset()
            self.immobility_detector.reset()
            self.status = SystemStatus(is_running=not self._shutting_down)
            self.frame_count = 0
            self.start_time = None
            self.recent_frame_times = []
            self.last_fall_time = None
            self.held_risk_level = 'normal'
            self.held_risk_until = None
            self.held_events = []
            self.hands_up_since = None
            self.upright_since = None
            self.pending_demo_event = None
            self._pending_demo_has_ts = False
            self.last_db_log.clear()
            self.frame_buffer.clear()
            self.last_record_time = None
            records_dir = os.path.join(config.BASE_DIR, 'static', 'records')
            os.makedirs(records_dir, exist_ok=True)

    def shutdown(self):
        """Giải phóng tài nguyên MediaPipe, đóng các luồng ghi hộp đen và dừng engine an toàn (idempotent)."""
        if self._shutdown_done.is_set():
            return

        with self._shutdown_lock:
            if self._shutdown_done.is_set() or self._shutdown_in_progress:
                return
            self._shutdown_in_progress = True
            try:
                self._shutting_down = True
                self.status.is_running = False
                with self._lock:
                    self._shutting_down = True
                    self.status.is_running = False

                with self._bb_lock:
                    threads = list(self._blackbox_threads)
                for t in threads:
                    if t.is_alive() and t is not threading.current_thread():
                        t.join(timeout=5.0)

                with self._bb_lock:
                    writers = list(self._active_writers)
                    self._active_writers.clear()
                for writer in writers:
                    try:
                        writer.release()
                    except Exception:
                        pass

                try:
                    self.pose_estimator.close()
                except Exception:
                    pass
                try:
                    self.environment_analyzer.close()
                except Exception:
                    pass
            finally:
                self._shutdown_done.set()
                self._shutdown_in_progress = False

    def _compute_blackbox_fps(self, buffered_items) -> float:
        cfg_fps = float(getattr(config, 'CAMERA_FPS', 30.0) or 30.0)
        max_fps = max(5.0, cfg_fps)
        if len(buffered_items) >= 2:
            dt = buffered_items[-1][0] - buffered_items[0][0]
            if dt > 0.05:
                return max(5.0, min(max_fps, (len(buffered_items) - 1) / dt))
        status_fps = float(getattr(self.status, 'fps', 0.0) or 0.0)
        if status_fps >= 5.0:
            return min(max_fps, status_fps)
        return max(5.0, min(max_fps, cfg_fps))

    def _save_blackbox_record(self, buffered_items, record_ts: Optional[float] = None):
        tmp_path = None
        out = None
        try:
            min_frames = max(2, int(getattr(config, 'BLACKBOX_MIN_FRAMES', 5)))
            if not buffered_items or len(buffered_items) < min_frames:
                return

            records_dir = os.path.join(config.BASE_DIR, 'static', 'records')
            os.makedirs(records_dir, exist_ok=True)

            base_ts = float(record_ts) if record_ts is not None else float(buffered_items[-1][0])
            ts_int = max(0, int(base_ts))
            with self._bb_lock:
                self._blackbox_seq += 1
                seq = self._blackbox_seq

            filename = os.path.join(records_dir, f"incident_{ts_int}.mp4")
            if os.path.exists(filename):
                filename = os.path.join(records_dir, f"incident_{ts_int}_{seq}.mp4")
            tmp_path = os.path.join(records_dir, f".tmp_incident_{os.getpid()}_{threading.get_ident()}_{seq}.mp4")

            fps = self._compute_blackbox_fps(buffered_items)
            h, w = buffered_items[-1][1].shape[:2]

            # Ưu tiên H.264 qua MSMF để phát trực tiếp trên mọi trình duyệt, fallback về mp4v
            out = cv2.VideoWriter(tmp_path, cv2.CAP_MSMF, cv2.VideoWriter_fourcc(*'avc1'), fps, (w, h))
            if not out.isOpened():
                out.release()
                out = cv2.VideoWriter(tmp_path, cv2.VideoWriter_fourcc(*'mp4v'), fps, (w, h))

            if not out.isOpened():
                out.release()
                out = None
                logger.error("Blackbox Error: Không thể mở VideoWriter.")
                return

            with self._bb_lock:
                self._active_writers.add(out)

            written = 0
            for _, frm in buffered_items:
                if frm.shape[0] != h or frm.shape[1] != w:
                    frm = cv2.resize(frm, (w, h))
                out.write(frm)
                written += 1

            with self._bb_lock:
                self._active_writers.discard(out)
            out.release()
            out = None

            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) <= 0:
                logger.warning("Blackbox Warning: File tạm rỗng, bỏ qua lưu clip.")
                return

            cap = cv2.VideoCapture(tmp_path)
            readable_frames = 0
            opened = cap.isOpened()
            if opened:
                while readable_frames < min_frames:
                    ok, _ = cap.read()
                    if not ok:
                        break
                    readable_frames += 1
            cap.release()

            if not opened or readable_frames < min_frames:
                logger.warning(
                    f"Blackbox Warning: Clip không đủ frame hợp lệ (opened={opened}, readable={readable_frames}), hủy lưu."
                )
                return

            os.replace(tmp_path, filename)
            tmp_path = None
            logger.info(f"Blackbox record saved: {filename} ({written} frames @ {fps:.1f} FPS)")

            # Giới hạn dung lượng hộp đen trên đĩa
            max_files = int(getattr(config, 'BLACKBOX_MAX_FILES', 50))
            if max_files > 0:
                mp4_files = [
                    os.path.join(records_dir, f)
                    for f in os.listdir(records_dir)
                    if f.endswith('.mp4') and not f.startswith('.tmp_')
                ]
                if len(mp4_files) > max_files:
                    mp4_files.sort(key=os.path.getmtime)
                    for old_file in mp4_files[:len(mp4_files) - max_files]:
                        try:
                            os.remove(old_file)
                        except OSError:
                            pass
        except Exception as e:
            logger.error(f"Blackbox Error: {e}")
        finally:
            if out is not None:
                with self._bb_lock:
                    self._active_writers.discard(out)
                try:
                    out.release()
                except Exception:
                    pass
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            with self._bb_lock:
                self._blackbox_threads.discard(threading.current_thread())
