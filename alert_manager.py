import logging
import os
import platform
import smtplib
import textwrap
import threading
import time
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional, Tuple

import cv2
import requests

import config
from models import AlertInfo

logger = logging.getLogger(__name__)

SEVERITY_RANK = {'normal': 0, 'low': 1, 'medium': 2, 'high': 3, 'critical': 4}


def _normalize_list(value) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return []


class AlertManager:
    def __init__(self):
        self._lock = threading.Lock()
        self.last_alerts: Dict[str, Tuple[Optional[float], int]] = {}

    def send_alert(self, alert_info: AlertInfo, current_time: Optional[float] = None) -> bool:
        ntfy_topic = str(getattr(config, 'NTFY_TOPIC', '') or '').strip()
        ntfy_ready = bool(ntfy_topic)

        email_enabled = bool(getattr(config, 'EMAIL_ENABLED', True))
        smtp_user = str(
            getattr(config, 'SMTP_USER', '')
            or getattr(config, 'EMAIL_FROM', '')
            or os.getenv('STROKE_EMAIL_FROM', '')
            or ''
        ).strip()
        smtp_pass = str(
            getattr(config, 'SMTP_PASS', '')
            or getattr(config, 'EMAIL_PASSWORD', '')
            or os.getenv('STROKE_EMAIL_PASSWORD', '')
            or ''
        ).strip()
        receivers = _normalize_list(getattr(config, 'RECEIVER_EMAIL', ''))
        if not receivers:
            receivers = _normalize_list(getattr(config, 'EMAIL_TO', []))
        if not receivers:
            receivers = _normalize_list(os.getenv('STROKE_EMAIL_TO', ''))
        email_ready = bool(email_enabled and receivers and smtp_user and smtp_pass)

        tg_enabled = bool(getattr(config, 'TELEGRAM_ENABLED', True))
        tg_token = str(
            getattr(config, 'TELEGRAM_BOT_TOKEN', '')
            or os.getenv('STROKE_TELEGRAM_TOKEN', '')
            or ''
        ).strip()
        tg_chat_ids = _normalize_list(getattr(config, 'TELEGRAM_CHAT_IDS', []))
        if not tg_chat_ids:
            tg_chat_ids = _normalize_list(os.getenv('STROKE_TELEGRAM_CHAT_IDS', ''))
        telegram_ready = bool(tg_enabled and tg_token and tg_chat_ids)

        if not ntfy_ready and not email_ready and not telegram_ready:
            logger.warning("Bỏ qua gửi cảnh báo: chưa cấu hình Ntfy, Email SMTP hoặc Telegram.")
            return False

        now = float(current_time) if current_time is not None else time.time()
        ev_type = alert_info.event.event_type
        sev_rank = SEVERITY_RANK.get(alert_info.event.severity, 0)
        cooldown = float(getattr(config, 'ALERT_COOLDOWN', 60))

        with self._lock:
            prev_ts, prev_rank = self.last_alerts.get(ev_type, (None, -1))
            if prev_ts is not None and sev_rank <= prev_rank and (now - prev_ts) < cooldown:
                return False
            self.last_alerts[ev_type] = (now, sev_rank)

        logger.warning(f"!!! PHÁT ĐI CẢNH BÁO: {ev_type} - Mức độ: {alert_info.event.severity}")

        snapshot = alert_info.frame_snapshot.copy() if hasattr(alert_info.frame_snapshot, 'copy') else None
        alert_copy = AlertInfo(
            event=alert_info.event,
            location=alert_info.location,
            camera_id=alert_info.camera_id,
            frame_snapshot=snapshot,
            alert_sent=True,
            alert_time=now,
        )

        # 1. Gửi qua Ntfy (Điện thoại)
        if ntfy_ready:
            threading.Thread(target=self._send_ntfy, args=(alert_copy, ntfy_topic), daemon=True).start()

        # 2. Gửi qua Email
        if email_ready:
            threading.Thread(
                target=self._send_email,
                args=(alert_copy, smtp_user, smtp_pass, receivers),
                daemon=True,
            ).start()

        # 3. Gửi qua Telegram (nếu được cấu hình)
        if telegram_ready:
            threading.Thread(
                target=self._send_telegram,
                args=(alert_copy, tg_token, tg_chat_ids),
                daemon=True,
            ).start()

        return True

    def _get_patient_info_str(self) -> str:
        name = getattr(config, 'PATIENT_NAME', '') or 'Chưa cập nhật'
        age = getattr(config, 'PATIENT_AGE', '') or 'N/A'
        phone = getattr(config, 'EMERGENCY_PHONE', '') or 'Chưa cập nhật'
        return f"Bệnh nhân: {name} ({age} tuổi)\nSĐT Khẩn cấp: {phone}"

    @staticmethod
    def _encode_snapshot(frame) -> Optional[bytes]:
        if not getattr(config, 'ALERT_INCLUDE_SNAPSHOT', True):
            return None
        if frame is None or getattr(frame, 'size', 0) <= 0:
            return None
        try:
            ok, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if ok:
                return buf.tobytes()
        except Exception as e:
            logger.debug(f"Lỗi mã hóa ảnh snapshot: {e}")
        return None

    def _send_ntfy(self, alert_info: AlertInfo, topic: str):
        try:
            patient_info = self._get_patient_info_str()
            message = (
                f"Phát hiện: {alert_info.event.description}\n"
                f"Mức độ: {alert_info.event.severity.upper()}\n\n"
                f"{patient_info}"
            )
            # Header HTTP phải thuần ASCII/Latin-1 để tránh UnicodeEncodeError
            headers = {
                "Title": f"CANH BAO DOT QUY: {alert_info.event.event_type.upper()}",
                "Priority": "high",
                "Tags": "warning,skull",
            }
            resp = requests.post(
                f"https://ntfy.sh/{topic}",
                data=message.encode('utf-8'),
                headers=headers,
                timeout=5,
            )
            if resp.status_code >= 400:
                logger.error(f"Lỗi Ntfy HTTP {resp.status_code}: {resp.text[:200]}")
            else:
                logger.info("Đã gửi cảnh báo Ntfy")
        except Exception as e:
            logger.error(f"Lỗi Ntfy: {e}")

    def _send_telegram(self, alert_info: AlertInfo, bot_token: str, chat_ids: List[str]):
        try:
            patient_info = self._get_patient_info_str()
            caption = (
                f"CẢNH BÁO ĐỘT QUỴ - {alert_info.event.event_type.upper()}\n"
                f"Mức độ: {alert_info.event.severity.upper()}\n"
                f"Độ tin cậy: {alert_info.event.confidence * 100:.1f}%\n"
                f"Chi tiết: {alert_info.event.description}\n\n"
                f"{patient_info}"
            )
            snap_bytes = self._encode_snapshot(alert_info.frame_snapshot)

            for chat_id in chat_ids:
                try:
                    if snap_bytes:
                        resp = requests.post(
                            f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                            data={"chat_id": chat_id, "caption": caption[:1024]},
                            files={"photo": ("snapshot.jpg", snap_bytes, "image/jpeg")},
                            timeout=5,
                        )
                    else:
                        resp = requests.post(
                            f"https://api.telegram.org/bot{bot_token}/sendMessage",
                            json={"chat_id": chat_id, "text": caption},
                            timeout=5,
                        )
                    if resp.status_code >= 400:
                        logger.error(f"Lỗi Telegram HTTP {resp.status_code}: {resp.text[:200]}")
                except Exception as e:
                    logger.error(f"Lỗi Telegram tới {chat_id}: {e}")
        except Exception as e:
            logger.error(f"Lỗi Telegram: {e}")

    def _send_email(self, alert_info: AlertInfo, sender: str, password: str, receivers):
        try:
            recipient_list = _normalize_list(receivers)
            if not recipient_list:
                return

            msg = MIMEMultipart()
            msg['From'] = sender
            msg['To'] = ", ".join(recipient_list)
            msg['Subject'] = f"[KHẨN CẤP] CẢNH BÁO ĐỘT QUỴ - {alert_info.event.event_type.upper()}"

            patient_info = self._get_patient_info_str()
            template = textwrap.dedent("""\
                HỆ THỐNG GIÁM SÁT Y TẾ AI PHÁT HIỆN SỰ CỐ:

                - Loại sự cố: {description}
                - Mức độ: {severity}
                - Độ tin cậy AI: {confidence:.1f}%

                THÔNG TIN BỆNH NHÂN:
                {patient_info}

                Vui lòng kiểm tra ngay lập tức!
            """)
            body = template.format(
                description=alert_info.event.description,
                severity=alert_info.event.severity.upper(),
                confidence=alert_info.event.confidence * 100,
                patient_info=patient_info,
            )

            msg.attach(MIMEText(body, 'plain', 'utf-8'))

            snap_bytes = self._encode_snapshot(alert_info.frame_snapshot)
            if snap_bytes:
                img_part = MIMEImage(snap_bytes, name="snapshot.jpg")
                img_part.add_header('Content-Disposition', 'attachment', filename="snapshot.jpg")
                msg.attach(img_part)

            smtp_server = getattr(config, 'EMAIL_SMTP_SERVER', 'smtp.gmail.com')
            smtp_port = int(getattr(config, 'EMAIL_SMTP_PORT', 587))
            with smtplib.SMTP(smtp_server, smtp_port, timeout=10) as server:
                server.starttls()
                server.login(sender, password)
                server.send_message(msg, to_addrs=recipient_list)
            logger.info(f"Đã gửi cảnh báo Email tới {', '.join(recipient_list)}")
        except Exception as e:
            logger.error(f"Lỗi gửi Email: {e}")
