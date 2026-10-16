import time
import collections
import threading
import cv2
import os
import numpy as np
import logging

from pose_estimator import PoseEstimator
from fall_detector import FallDetector
from neurological_detector import NeurologicalDetector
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
    Hệ thống điều phối chính, kết nối các detector và đánh giá rủi ro tổng thể:
    - Tích hợp Post-Fall Escalation (tự động nâng cấp mức nguy hiểm nếu bất động sau khi ngã)
    - Tích hợp Risk Hold Latch (giữ mức cảnh báo trên giao diện trong RISK_HOLD_SECONDS để tránh nhấp nháy)
    - Tích hợp cử chỉ SOS / Hủy cảnh báo (giơ 2 tay qua đầu hoặc tự đứng dậy vững vàng)
    - Vẽ trạng thái trực quan (bao gồm cả trường hợp ngã khuất khung hình camera)
    """
    def __init__(self):
        self.pose_estimator = PoseEstimator()
        self.fall_detector = FallDetector()
        self.seizure_detector = NeurologicalDetector()
        self.immobility_detector = ImmobilityDetector()
        self.environment_analyzer = EnvironmentAnalyzer()
        self.alert_manager = AlertManager()

        self.status = SystemStatus(is_running=True)
        self.frame_count = 0
        self.start_time = time.time()
        self.last_heartbeat = time.time() + 60.0

        # Trạng thái bộ nhớ rủi ro & hậu té ngã
        self.last_fall_time = 0.0
        self.held_risk_level = 'normal'
        self.held_risk_until = 0.0
        self.held_events = []
        self.hands_up_since = 0.0
        self.upright_since = 0.0
        self.pending_demo_event = None

        # Blackbox
        self.frame_buffer = collections.deque(maxlen=150)
        self.last_record_time = 0
        if not os.path.exists('static/records'):
            os.makedirs('static/records')

    def trigger_demo_event(self, event_type: str):
        """Kích hoạt nhanh sự kiện mô phỏng phục vụ trình diễn / lấy số liệu báo cáo."""
        now = time.time()
        if event_type == 'reset':
            self.held_risk_level = 'normal'
            self.held_risk_until = 0.0
            self.held_events = []
            self.fall_detector.reset()
            self.seizure_detector.reset()
            self.immobility_detector.reset()
            self.pending_demo_event = None
            return

        presets = {
            'fall': ('fall', 0.94, 'critical', 'Phát hiện té ngã đột ngột! Vận tốc rơi: 1.65 L/s, Góc thân: 24.5° [Demo]'),
            'seizure': ('seizure', 0.96, 'critical', 'Phát hiện co giật toàn thân (3 bộ phận dao động mạnh, 14 lần đảo chiều) [Demo]'),
            'tia_ataxia': ('tia_ataxia', 0.88, 'high', 'Cảnh báo Tiền Đột Quỵ (TIA): Phát hiện cổ tay rung giật mất kiểm soát tại chỗ [Demo]'),
            'immobility': ('immobility', 0.91, 'critical', 'Nằm bất động trên sàn suốt 15 giây (độ lệch: 0.012 L) [Demo]'),
        }
        if event_type in presets:
            ev_type, conf, sev, desc = presets[event_type]
            self.pending_demo_event = DetectionEvent(
                event_type=ev_type,
                confidence=conf,
                severity=sev,
                timestamp=now,
                description=desc
            )

    def process_frame(self, frame: np.ndarray) -> dict:
        """Xử lý một frame ảnh qua toàn bộ pipeline phát hiện."""
        self.frame_buffer.append(frame.copy())
        self.frame_count += 1
        current_time = time.time()
        self.status.uptime_seconds = current_time - self.start_time

        # Tính toán FPS thời gian thực chính xác theo cửa sổ 15 frame gần nhất
        if not hasattr(self, 'recent_frame_times'):
            self.recent_frame_times = []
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
        pose_data = self.pose_estimator.process_frame(frame)
        self.status.person_detected = pose_data is not None and getattr(pose_data, 'is_detected', False)

        if self.status.person_detected:
            annotated_frame = self.pose_estimator.draw_landmarks(annotated_frame, pose_data)

        # 2a. Luôn chạy các module phát hiện (kể cả khi mất dấu người để FallDetector bắt sự kiện rơi khuất góc)
        fall_event = self.fall_detector.update(pose_data, frame)
        seizure_event = self.seizure_detector.update(pose_data, frame)
        immobility_event = self.immobility_detector.update(pose_data, frame)

        raw_events = [e for e in (fall_event, seizure_event, immobility_event) if e is not None]
        if self.pending_demo_event is not None:
            raw_events.append(self.pending_demo_event)
            self.pending_demo_event = None

        # 2b. Kiểm tra cử chỉ hủy cảnh báo ("Tôi ổn" = giơ 2 cổ tay cao hơn mũi, hoặc tự đứng dậy vững)
        if self.status.person_detected and self._check_cancel_or_recovery(pose_data, current_time):
            self.held_risk_level = 'normal'
            self.held_risk_until = 0.0
            self.held_events = []
            raw_events = []

        # 2c. Phân tích môi trường (chặn báo giả khi nằm trên giường/sofa, trừ co giật toàn thân hoặc khi bật DEMO_MODE)
        demo_mode = getattr(config, 'DEMO_MODE', False)
        env_result = self.environment_analyzer.analyze(frame, pose_data) if (self.status.person_detected and not demo_mode) else {}

        filtered_events = []
        for event in raw_events:
            # Co giật (seizure) hoặc TIA không bị chặn bởi giường/sofa vì co giật trên giường vẫn nguy hiểm
            if env_result.get('suppress_alert', False) and event.event_type in ('fall', 'immobility'):
                event.suppressed = True
                event.suppression_reason = env_result.get('reason', 'Đã chặn do nằm trong vùng an toàn')

            if not event.suppressed and event.confidence >= config.CONFIDENCE_THRESHOLD:
                filtered_events.append(event)

        events = filtered_events

        # 2d. Post-Fall Escalation: Nếu vừa ngã trong vòng 5 phút mà nằm bất động -> nâng 1 cấp nguy hiểm
        for event in events:
            if event.event_type == 'fall':
                self.last_fall_time = current_time
            elif event.event_type == 'immobility' and self.last_fall_time > 0:
                if (current_time - self.last_fall_time) <= getattr(config, 'POST_FALL_ESCALATION_WINDOW', 300.0):
                    new_rank = min(4, SEVERITY_RANK.get(event.severity, 1) + 1)
                    event.severity = RANK_TO_SEVERITY[new_rank]
                    event.confidence = min(0.99, event.confidence + 0.15)
                    event.description += " (Nguy cấp: Bất động sau cú ngã!)"

        # 2e. Multi-signal boost (tăng độ tin cậy nếu có nhiều dấu hiệu cùng lúc)
        if len(events) >= 2:
            for event in events:
                event.confidence = min(1.0, event.confidence + config.MULTI_SIGNAL_BOOST)

        # 2f. Đánh giá mức độ rủi ro và giữ trạng thái (Risk Hold Latch) để giao diện không bị nhấp nháy
        instant_risk = self._assess_risk(events)
        hold_sec = getattr(config, 'RISK_HOLD_SECONDS', 15.0)

        if SEVERITY_RANK[instant_risk] > 0:
            if SEVERITY_RANK[instant_risk] >= SEVERITY_RANK[self.held_risk_level] or current_time >= self.held_risk_until:
                self.held_risk_level = instant_risk
            self.held_risk_until = current_time + hold_sec
            self.held_events = events
        elif current_time >= self.held_risk_until:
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
            if event.severity in ('medium', 'high', 'critical') or demo_mode:
                last_time = getattr(self, f'last_db_log_{event.event_type}', 0)
                if current_time - last_time > db_cooldown:
                    database.log_event(event.event_type, event.severity, event.confidence, event.description)
                    setattr(self, f'last_db_log_{event.event_type}', current_time)
            self.status.event_history.append(event.to_dict())
            if len(self.status.event_history) > 200:
                self.status.event_history = self.status.event_history[-100:]

        # 2g. Quyết định gửi cảnh báo khẩn cấp
        if self._should_send_alert(events):
            highest_risk_event = max(events, key=lambda e: (SEVERITY_RANK.get(e.severity, 0), e.confidence))
            alert_info = AlertInfo(event=highest_risk_event, frame_snapshot=frame)
            if self.alert_manager.send_alert(alert_info):
                alert_sent = True
                self.status.total_alerts_sent += 1

            record_cooldown = 15 if demo_mode else 60
            should_record = (risk_level == 'critical') or (demo_mode and risk_level in ('high', 'critical'))
            if should_record and (current_time - getattr(self, 'last_record_time', 0) > record_cooldown):
                self.last_record_time = current_time
                frames_to_save = list(self.frame_buffer)
                threading.Thread(target=self._save_blackbox_record, args=(frames_to_save,), daemon=True).start()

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
        Kiểm tra nếu người dùng giơ 2 tay cao hơn đầu (Cancel Gesture) hoặc đã đứng thẳng trở lại
        để tự động xóa mức cảnh báo đang giữ (held_risk_level).
        """
        if self.held_risk_level == 'normal':
            self.hands_up_since = 0.0
            self.upright_since = 0.0
            return False

        # 1. Cử chỉ giơ 2 tay qua đầu
        vis_th = getattr(config, 'MIN_LANDMARK_VISIBILITY', 0.5)
        hands_up = (
            pose_data.is_visible('left_wrist', vis_th) and
            pose_data.is_visible('right_wrist', vis_th) and
            pose_data.left_wrist[1] < pose_data.nose_y and
            pose_data.right_wrist[1] < pose_data.nose_y
        )
        if hands_up:
            if self.hands_up_since == 0.0:
                self.hands_up_since = now
            elif (now - self.hands_up_since) >= getattr(config, 'CANCEL_GESTURE_SECONDS', 2.0):
                self.hands_up_since = 0.0
                self.fall_detector.reset()
                self.immobility_detector.reset()
                return True
        else:
            self.hands_up_since = 0.0

        # 2. Tự đứng dậy vững vàng trong AUTO_CANCEL_IF_UPRIGHT_SECONDS
        if pose_data.posture == 'upright':
            if self.upright_since == 0.0:
                self.upright_since = now
            elif (now - self.upright_since) >= getattr(config, 'AUTO_CANCEL_IF_UPRIGHT_SECONDS', 3.0):
                self.upright_since = 0.0
                self.fall_detector.reset()
                self.immobility_detector.reset()
                return True
        else:
            self.upright_since = 0.0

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

        # Mức độ rủi ro (Top-left)
        cv2.rectangle(frame, (10, 10), (235, 50), color, -1)
        text_color = (0, 0, 0) if risk_level in ('normal', 'low') else (255, 255, 255)
        cv2.putText(frame, f"Risk: {risk_level.upper()}", (20, 38),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, text_color, 2)

        # Nhãn tư thế hiện tại (ngay dưới hộp Risk)
        if pose_data and pose_data.is_detected:
            posture_label = f"Posture: {pose_data.posture.upper()} ({pose_data.body_angle:.0f} deg)"
            cv2.putText(frame, posture_label, (14, 72),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        if getattr(config, 'DEMO_MODE', False):
            cv2.rectangle(frame, (10, 82), (245, 110), (0, 140, 255), -1)
            cv2.putText(frame, "DEMO MODE: SENSITIVE", (18, 102),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        # Thông số FPS (Top-right)
        fps_text = f"FPS: {self.status.fps:.1f}"
        (tw, _), _ = cv2.getTextSize(fps_text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
        cv2.putText(frame, fps_text, (frame.shape[1] - tw - 20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

        # Hiển thị các sự kiện (Bottom)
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
        self.fall_detector.reset()
        self.seizure_detector.reset()
        self.immobility_detector.reset()
        self.status = SystemStatus(is_running=True)
        self.frame_count = 0
        self.start_time = time.time()
        self.last_heartbeat = time.time() + 60.0
        self.last_fall_time = 0.0
        self.held_risk_level = 'normal'
        self.held_risk_until = 0.0
        self.held_events = []
        self.frame_buffer = collections.deque(maxlen=150)
        self.last_record_time = 0
        if not os.path.exists('static/records'):
            os.makedirs('static/records')

    def _save_blackbox_record(self, frames):
        try:
            if not frames:
                return
            timestamp = int(time.time())
            filename = f"static/records/incident_{timestamp}.mp4"
            h, w = frames[0].shape[:2]
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(filename, fourcc, 30.0, (w, h))
            for f in frames:
                out.write(f)
            out.release()
            logger.info(f"Blackbox record saved: {filename}")
        except Exception as e:
            logger.error(f"Blackbox Error: {e}")
