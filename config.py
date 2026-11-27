"""
Stroke Detection System - Configuration
Cấu hình trung tâm cho hệ thống phát hiện đột quỵ.
Điều chỉnh các tham số tại đây để tinh chỉnh độ nhạy của hệ thống.

Quy ước đơn vị:
  - Tọa độ ảnh được chuẩn hóa [0, 1]; y = 0 là đỉnh khung hình.
  - "L" = chiều dài khung xương 2D (mũi→vai→hông→gối→mắt cá) của người đang theo dõi.
    Các ngưỡng chuyển động tính theo L nên KHÔNG phụ thuộc khoảng cách tới camera.
"""

import json
import math
import os
import shutil
import tempfile
from typing import Optional
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")      # Chứa file model tải về tự động
DATA_DIR = os.path.join(BASE_DIR, "data")          # Chứa safe zones, cài đặt người dùng
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
USER_SETTINGS_FILE = SETTINGS_FILE                 # Alias tương thích ngược cho dashboard.py
_DEFAULT_SETTINGS_FILE = SETTINGS_FILE
DB_PATH = os.path.join(BASE_DIR, "health_guard.db")


def _resolve_settings_path(path: Optional[str] = None, *, prefer_user_alias: bool = False) -> str:
    if path is not None:
        return path
    if prefer_user_alias and SETTINGS_FILE == _DEFAULT_SETTINGS_FILE and USER_SETTINGS_FILE != _DEFAULT_SETTINGS_FILE:
        return USER_SETTINGS_FILE
    return SETTINGS_FILE


def _parse_camera_source(raw):
    s = str(raw).strip() if raw is not None else "0"
    if not s:
        return 0
    return int(s) if s.isdigit() else s


# ╔══════════════════════════════════════════════════════════╗
# ║                    CAMERA SETTINGS                       ║
# ╚══════════════════════════════════════════════════════════╝
CAMERA_SOURCE = _parse_camera_source(os.getenv("STROKE_CAMERA_SOURCE", "0"))
# "0" = webcam mặc định, "1" = webcam thứ 2,
# "rtsp://admin:password@192.168.1.100:554/stream" = IP camera,
# "video.mp4" = file video (dùng để thử nghiệm với dataset té ngã)
CAMERA_ID = "cam_01"
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS = 30
TARGET_PROCESS_FPS = 30               # Xử lý toàn bộ frame để đạt FPS cao mượt mà
PROCESS_EVERY_N_FRAMES = 1

# ╔══════════════════════════════════════════════════════════╗
# ║                 POSE ESTIMATION (MediaPipe)              ║
# ╚══════════════════════════════════════════════════════════╝
POSE_MODEL_COMPLEXITY = 1             # 0 = lite (siêu nhanh), 1 = full (cân bằng mượt mà), 2 = heavy
POSE_MODEL_VARIANT = {0: "lite", 1: "full", 2: "heavy"}.get(POSE_MODEL_COMPLEXITY, "full")
POSE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    f"pose_landmarker_{POSE_MODEL_VARIANT}/float16/latest/pose_landmarker_{POSE_MODEL_VARIANT}.task"
)
POSE_MODEL_PATH = os.path.join(ASSETS_DIR, f"pose_landmarker_{POSE_MODEL_VARIANT}.task")
MAX_POSES = 1                         # Tối ưu hóa cho 1 bệnh nhân trong khung hình để đạt FPS tối đa
MIN_DETECTION_CONFIDENCE = 0.75
MIN_TRACKING_CONFIDENCE = 0.75
MIN_LANDMARK_VISIBILITY = 0.5         # Bỏ qua điểm bị che khuất khi phân tích cử chỉ / bất động

# ╔══════════════════════════════════════════════════════════╗
# ║                  POSTURE CLASSIFICATION                  ║
# ║  height_ratio = độ cao theo phương dọc / L               ║
# ║  Đứng ≈ 0.9-1.0 | Ngồi ghế ≈ 0.7 | Nằm ≈ 0.1-0.35         ║
# ╚══════════════════════════════════════════════════════════╝
UPRIGHT_ANGLE = 60.0                  # Góc thân ≥ 60° và height_ratio ≥ 0.8 → đứng
UPRIGHT_HEIGHT_RATIO = 0.8
LYING_ANGLE = 45.0                    # Góc thân < 45° → thân nằm ngang
LYING_HEIGHT_RATIO = 0.55             # height_ratio < 0.55 (kèm thân ngang) → nằm
LYING_ASPECT_RATIO = 1.0              # Khung bao rộng > cao → nằm
CRUMPLED_HEIGHT_RATIO = 0.35          # height_ratio rất thấp → gục/co quắp dù góc thân bất kỳ
POSTURE_STABLE_SECONDS = 0.25         # Thời gian duy trì tối thiểu để chuyển trạng thái tư thế

# ╔══════════════════════════════════════════════════════════╗
# ║                  FALL DETECTION                          ║
# ║  Ngã = hạ thấp NHANH + kết thúc ở tư thế nằm/gục         ║
# ╚══════════════════════════════════════════════════════════╝
FALL_VELOCITY_THRESHOLD = 1.2         # Tốc độ rơi của thân (L/giây). Ngồi xuống ≈ 0.2-0.6, ngã > 1.2
FALL_VELOCITY_WINDOW = 0.35           # Khoảng thời gian dùng để đo vận tốc (giây)
FALL_DETECTION_WINDOW = 2.0           # Từ lúc rơi nhanh đến lúc nằm phải ≤ 2 giây
FALL_RECOVERY_TIMEOUT = 3.0           # Chờ tự đứng dậy trước khi xác nhận ngã (giây)
FALL_GETUP_CONFIRM = 1.0              # Phải đứng thẳng liên tục ≥ 1 giây mới tính là đã dậy
FALL_LOST_TIMEOUT = 5.0               # Mất dấu người ngay sau khi rơi nhanh quá 5 giây → cảnh báo

# ╔══════════════════════════════════════════════════════════╗
# ║              IMMOBILITY DETECTION                        ║
# ║  Nằm bất động (ngoài giường/sofa) → leo thang theo thời gian ║
# ╚══════════════════════════════════════════════════════════╝
IMMOBILITY_MOVEMENT_THRESHOLD = 0.08  # Dịch chuyển trung bình > 0.08 L so với tư thế mỏ neo → có cử động
USER_IMMOBILITY_TIMEOUT = 10.0        # Ngưỡng mức 'high' do người dùng tùy chỉnh
IMMOBILITY_SEVERITY_STEPS = [         # (giây bất động, mức độ). Cảnh báo ra ngoài từ mức 'high'
    (3.0, "low"),
    (6.0, "medium"),
    (10.0, "high"),
    (15.0, "critical"),
]
IMMOBILITY_TIMEOUT = IMMOBILITY_SEVERITY_STEPS[0][0]

# ╔══════════════════════════════════════════════════════════╗
# ║        NEUROLOGICAL / SEIZURE DETECTION (OPTIONAL)       ║
# ║  NeurologicalDetector / SeizureDetector là module tùy    ║
# ║  chọn, đứng độc lập (chưa gắn mặc định vào Risk Engine). ║
# ╚══════════════════════════════════════════════════════════╝
SEIZURE_WINDOW_SECONDS = 3.0          # Cửa sổ trượt phân tích dao động (giây)
SEIZURE_FREQUENCY_MIN = 2.0           # Tần số dao động tối thiểu (Hz)
SEIZURE_HYSTERESIS = 0.035            # Dải trễ chuẩn hóa theo L để khử nhiễu rung camera
SEIZURE_MIN_BODY_PARTS = 2            # Số bộ phận dao động đồng thời tối thiểu
SEIZURE_MIN_DURATION = 1.2            # Thời lượng co giật tối thiểu (giây)
SEIZURE_MAX_TORSO_SHIFT = 0.25        # Độ dịch chuyển thân tối đa (L) để loại trừ đi bộ
SEIZURE_REQUIRE_LOW_POSTURE = True    # Chỉ tính co giật khi ở tư thế nằm/gục
SEIZURE_MIN_FPS = 8.0                 # FPS tối thiểu để đảm bảo Nyquist cho dao động
SEIZURE_REPEAT_INTERVAL = 10.0        # Giãn cách lặp lại cảnh báo co giật (giây)

# ╔══════════════════════════════════════════════════════════╗
# ║             ENVIRONMENT ANALYSIS                         ║
# ║  Giường / sofa (tự động nhận diện) + vùng an toàn tự vẽ  ║
# ╚══════════════════════════════════════════════════════════╝
ENVIRONMENT_ANALYSIS_ENABLED = True
FURNITURE_DETECTION_ENABLED = True    # Dùng MediaPipe ObjectDetector (EfficientDet-Lite0, COCO)
OBJECT_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/object_detector/"
    "efficientdet_lite0/float16/latest/efficientdet_lite0.tflite"
)
OBJECT_MODEL_PATH = os.path.join(ASSETS_DIR, "efficientdet_lite0.tflite")
FURNITURE_LABELS = {"bed", "couch", "bench"}   # Bề mặt nằm nghỉ hợp lệ
FURNITURE_DETECTION_CONFIDENCE = 0.35
FURNITURE_REFRESH_SECONDS = 5.0       # Đồ nội thất ít di chuyển → chỉ quét lại mỗi 5 giây
FURNITURE_MEMORY_SECONDS = 600.0      # Nhớ vị trí giường kể cả khi bị người nằm che khuất
FURNITURE_ON_TOP_MARGIN = 0.10        # Phần thấp nhất của cơ thể phải cao hơn mép dưới giường 10%
                                      # → phân biệt "nằm TRÊN giường" với "ngã xuống sàn TRƯỚC giường"
SAFE_ZONES_FILE = os.path.join(DATA_DIR, "safe_zones.json")
SAFE_ZONES = []                       # [{'x1':0.1,'y1':0.5,'x2':0.4,'y2':0.9,'label':'bed'}]

# ╔══════════════════════════════════════════════════════════╗
# ║              RISK ASSESSMENT & BLACKBOX                  ║
# ╚══════════════════════════════════════════════════════════╝
CONFIDENCE_THRESHOLD = 0.55           # Độ tin cậy tối thiểu để tính là sự kiện hợp lệ
MULTI_SIGNAL_BOOST = 0.15             # Nhiều loại tín hiệu cùng lúc → tăng độ tin cậy
POST_FALL_ESCALATION_WINDOW = 300.0   # Bất động trong 5 phút sau cú ngã → tăng 1 mức nghiêm trọng
RISK_HOLD_SECONDS = 30.0              # Giữ mức rủi ro trên màn hình trong 30 giây sau sự kiện
BLACKBOX_MAX_FILES = 50               # Số lượng clip hộp đen tối đa lưu giữ trên ổ đĩa
BLACKBOX_MIN_FRAMES = 5               # Số frame tối thiểu để ghi nhận một clip hộp đen hợp lệ

# ╔══════════════════════════════════════════════════════════╗
# ║                 ALERT SYSTEM                             ║
# ╚══════════════════════════════════════════════════════════╝
ALERT_COOLDOWN = 60                   # Giây giữa 2 cảnh báo CÙNG LOẠI (mức nặng hơn thì gửi ngay)
ALERT_INCLUDE_SNAPSHOT = True         # Gửi kèm ảnh chụp camera qua Email
CANCEL_GESTURE_SECONDS = 2.0          # Giơ 2 tay lên quá đầu trong 2 giây = "Tôi ổn" → hủy cảnh báo
AUTO_CANCEL_IF_UPRIGHT_SECONDS = 3.0  # Đứng dậy vững trong 3 giây khi đang đếm ngược → hủy

# --- Email (SMTP) ---
EMAIL_SMTP_SERVER = os.getenv("STROKE_SMTP_SERVER", "smtp.gmail.com")
EMAIL_SMTP_PORT = int(os.getenv("STROKE_SMTP_PORT", "587"))
EMAIL_FROM = os.getenv("STROKE_EMAIL_FROM", "")
EMAIL_PASSWORD = os.getenv("STROKE_EMAIL_PASSWORD", "")
EMAIL_TO = [a.strip() for a in os.getenv("STROKE_EMAIL_TO", "").split(",") if a.strip()]
EMAIL_ENABLED = True

# --- Telegram Bot (Tùy chọn) ---
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = os.getenv("STROKE_TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_IDS = [c.strip() for c in os.getenv("STROKE_TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]

# --- Âm thanh tại chỗ ---
SOUND_ALERT_ENABLED = True

# ╔══════════════════════════════════════════════════════════╗
# ║                  DASHBOARD                               ║
# ╚══════════════════════════════════════════════════════════╝
DASHBOARD_ENABLED = True
DASHBOARD_HOST = "0.0.0.0"            # 0.0.0.0 = xem được từ điện thoại cùng mạng WiFi
DASHBOARD_PORT = 5000
DASHBOARD_PASSWORD = os.getenv("STROKE_DASHBOARD_PASSWORD", "")  # Đặt để bảo vệ quyền riêng tư

# ╔══════════════════════════════════════════════════════════╗
# ║                 LOGGING                                  ║
# ╚══════════════════════════════════════════════════════════╝
LOG_LEVEL = "INFO"
LOG_FILE = os.path.join(BASE_DIR, "stroke_detection.log")

# --- NTFY.SH Báo động từ xa ---
NTFY_TOPIC = "healthguard_batan_888"

PRIVACY_MODE = False  # Che mờ hình ảnh, chỉ hiển thị bộ xương
DEMO_MODE = False     # Chế độ trình diễn / bảo vệ: nới lỏng điều kiện cảnh báo để test & lấy số liệu báo cáo

# --- DATA MANAGEMENT & EMAIL ---
PATIENT_NAME = ""
PATIENT_AGE = ""
EMERGENCY_PHONE = ""
RECEIVER_EMAIL = ""
SMTP_USER = ""
SMTP_PASS = ""


def _coerce_bool(val) -> bool:
    """Chuyển đổi an toàn giá trị boolean từ JSON / string / số."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off", ""):
            return False
    return bool(val)


def apply_immobility_timeout(val: float):
    """Cập nhật ngưỡng thời gian phát hiện bất động và giữ lại cho lần tắt Demo Mode."""
    global USER_IMMOBILITY_TIMEOUT, IMMOBILITY_SEVERITY_STEPS, IMMOBILITY_TIMEOUT
    val = float(val)
    if not math.isfinite(val):
        raise ValueError("immobility_timeout must be finite")
    val = max(3.0, min(300.0, val))
    USER_IMMOBILITY_TIMEOUT = val
    if not DEMO_MODE:
        IMMOBILITY_SEVERITY_STEPS = [
            (round(val * 0.3, 1), "low"),
            (round(val * 0.6, 1), "medium"),
            (round(val * 1.0, 1), "high"),
            (round(val * 1.5, 1), "critical"),
        ]
        IMMOBILITY_TIMEOUT = IMMOBILITY_SEVERITY_STEPS[0][0]


def set_demo_mode(enabled: bool):
    """
    Bật / Tắt Chế độ Trình diễn (Demo Mode):
    - Khi BẬT (True): Nới lỏng các ngưỡng vận tốc, góc nghiêng, thời gian chờ và cho phép
      mô phỏng té ngã / bất động ngay khi ngồi trước webcam để test nhanh & lấy số liệu báo cáo.
    - Khi TẮT (False): Khôi phục toàn bộ ngưỡng chuẩn Y tế (Production) chống báo giả,
      vẫn bảo toàn ngưỡng bất động tùy chỉnh của người dùng.
    """
    global DEMO_MODE
    global LYING_ANGLE, FALL_VELOCITY_THRESHOLD, FALL_RECOVERY_TIMEOUT, FALL_GETUP_CONFIRM
    global IMMOBILITY_MOVEMENT_THRESHOLD, IMMOBILITY_SEVERITY_STEPS, IMMOBILITY_TIMEOUT
    global CONFIDENCE_THRESHOLD, RISK_HOLD_SECONDS, ALERT_COOLDOWN
    global CANCEL_GESTURE_SECONDS, AUTO_CANCEL_IF_UPRIGHT_SECONDS

    DEMO_MODE = _coerce_bool(enabled)
    if DEMO_MODE:
        LYING_ANGLE = 58.0
        FALL_VELOCITY_THRESHOLD = 0.45
        FALL_RECOVERY_TIMEOUT = 1.0
        FALL_GETUP_CONFIRM = 0.6

        IMMOBILITY_MOVEMENT_THRESHOLD = 0.10
        IMMOBILITY_SEVERITY_STEPS = [
            (2.0, "low"),
            (4.0, "medium"),
            (6.0, "high"),
            (8.0, "critical"),
        ]
        IMMOBILITY_TIMEOUT = IMMOBILITY_SEVERITY_STEPS[0][0]

        CONFIDENCE_THRESHOLD = 0.40
        RISK_HOLD_SECONDS = 8.0
        ALERT_COOLDOWN = 10
        CANCEL_GESTURE_SECONDS = 1.0
        AUTO_CANCEL_IF_UPRIGHT_SECONDS = 1.5
    else:
        LYING_ANGLE = 45.0
        FALL_VELOCITY_THRESHOLD = 1.2
        FALL_RECOVERY_TIMEOUT = 3.0
        FALL_GETUP_CONFIRM = 1.0

        IMMOBILITY_MOVEMENT_THRESHOLD = 0.08
        apply_immobility_timeout(USER_IMMOBILITY_TIMEOUT)

        CONFIDENCE_THRESHOLD = 0.55
        RISK_HOLD_SECONDS = 30.0
        ALERT_COOLDOWN = 60
        CANCEL_GESTURE_SECONDS = 2.0
        AUTO_CANCEL_IF_UPRIGHT_SECONDS = 3.0


def _current_settings_dict() -> dict:
    """Trả về dictionary chứa toàn bộ 12 cấu hình runtime đang hiệu lực."""
    return {
        "camera_source": CAMERA_SOURCE,
        "patient_name": PATIENT_NAME,
        "patient_age": PATIENT_AGE,
        "emergency_phone": EMERGENCY_PHONE,
        "receiver_email": RECEIVER_EMAIL,
        "smtp_user": SMTP_USER,
        "smtp_pass": SMTP_PASS,
        "ntfy_topic": NTFY_TOPIC,
        "immobility_timeout": float(USER_IMMOBILITY_TIMEOUT),
        "privacy_mode": bool(PRIVACY_MODE),
        "demo_mode": bool(DEMO_MODE),
        "sound_enabled": bool(SOUND_ALERT_ENABLED),
    }


def _apply_settings_dict(data: dict):
    """Áp dụng các khóa cấu hình hợp lệ từ dict vào module config."""
    global CAMERA_SOURCE, SOUND_ALERT_ENABLED, NTFY_TOPIC, PRIVACY_MODE
    global PATIENT_NAME, PATIENT_AGE, EMERGENCY_PHONE, RECEIVER_EMAIL, SMTP_USER, SMTP_PASS

    if not isinstance(data, dict):
        return
    if "camera_source" in data and str(data["camera_source"]).strip() != "":
        CAMERA_SOURCE = _parse_camera_source(data["camera_source"])
    if "immobility_timeout" in data:
        try:
            apply_immobility_timeout(float(data["immobility_timeout"]))
        except (TypeError, ValueError):
            pass
    if "sound_enabled" in data:
        SOUND_ALERT_ENABLED = _coerce_bool(data["sound_enabled"])
    if "ntfy_topic" in data:
        NTFY_TOPIC = str(data["ntfy_topic"] or "").strip()
    if "privacy_mode" in data:
        PRIVACY_MODE = _coerce_bool(data["privacy_mode"])
    if "demo_mode" in data:
        set_demo_mode(_coerce_bool(data["demo_mode"]))
    if "patient_name" in data:
        PATIENT_NAME = str(data["patient_name"] or "")
    if "patient_age" in data:
        PATIENT_AGE = str(data["patient_age"] or "")
    if "emergency_phone" in data:
        EMERGENCY_PHONE = str(data["emergency_phone"] or "")
    if "receiver_email" in data:
        RECEIVER_EMAIL = str(data["receiver_email"] or "").strip()
    if "smtp_user" in data:
        SMTP_USER = str(data["smtp_user"] or "").strip()
    if "smtp_pass" in data:
        SMTP_PASS = str(data["smtp_pass"] or "")


def load_settings(path: Optional[str] = None) -> dict:
    """Tải cấu hình runtime từ JSON (mặc định data/settings.json) và trả về dict."""
    target_path = _resolve_settings_path(path)
    if target_path and os.path.exists(target_path):
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _apply_settings_dict(data)
        except Exception:
            pass
    return _current_settings_dict()


def save_settings(updates: Optional[dict] = None, path: Optional[str] = None) -> dict:
    """Áp dụng updates (nếu có) và lưu bền vững cấu hình ra file JSON (atomic write)."""
    if isinstance(updates, dict):
        _apply_settings_dict(updates)
    payload = _current_settings_dict()
    target_path = os.path.abspath(_resolve_settings_path(path))
    target_dir = os.path.dirname(target_path)
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=target_dir, prefix="settings_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise
    return payload


def load_user_settings(path: Optional[str] = None) -> dict:
    """Alias tương thích ngược cho load_settings()."""
    return load_settings(path=_resolve_settings_path(path, prefer_user_alias=True))


def save_user_settings(updates: Optional[dict] = None, path: Optional[str] = None) -> dict:
    """Alias tương thích ngược cho dashboard.py."""
    return save_settings(updates=updates, path=_resolve_settings_path(path, prefer_user_alias=True))


def _download_asset(url: str, target_path: str):
    tmp_path = target_path + ".tmp"
    try:
        print(f"Downloading model to {target_path}...")
        with urllib.request.urlopen(url, timeout=15) as resp, open(tmp_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)
        os.replace(tmp_path, target_path)
    except Exception as e:
        print(f"Warning: failed to download {url}: {e}")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def ensure_models():
    """Tải các file model MediaPipe còn thiếu vào ASSETS_DIR (bỏ qua nếu HEALTHGUARD_SKIP_MODEL_DOWNLOAD=1)."""
    if os.getenv("HEALTHGUARD_SKIP_MODEL_DOWNLOAD", "").strip().lower() in ("1", "true", "yes"):
        return
    os.makedirs(ASSETS_DIR, exist_ok=True)
    if not os.path.exists(POSE_MODEL_PATH):
        _download_asset(POSE_MODEL_URL, POSE_MODEL_PATH)

    if FURNITURE_DETECTION_ENABLED and not os.path.exists(OBJECT_MODEL_PATH):
        _download_asset(OBJECT_MODEL_URL, OBJECT_MODEL_PATH)


load_settings(SETTINGS_FILE)
if os.getenv("STROKE_CAMERA_SOURCE", "").strip():
    CAMERA_SOURCE = _parse_camera_source(os.getenv("STROKE_CAMERA_SOURCE"))

ensure_models()
