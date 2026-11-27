from flask import Flask, render_template, Response, jsonify, request
import cv2
import hmac
import logging
import math
import os
import threading
import time
import csv
import io
from datetime import datetime


def create_app(engine_ref):
    """
    Creates and configures the Flask application for the dashboard.
    engine_ref: Reference to the StrokeRiskEngine instance for data access.
    """
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    app = Flask(__name__)
    engine_lock = getattr(engine_ref, '_lock', threading.RLock())

    import config as app_config
    import database as db_mod

    @app.before_request
    def check_auth():
        pwd = str(getattr(app_config, 'DASHBOARD_PASSWORD', '') or '')
        if not pwd:
            return None
        auth = request.authorization
        if not auth or not auth.password or not hmac.compare_digest(auth.password, pwd):
            return Response(
                'Authentication required',
                401,
                {'WWW-Authenticate': 'Basic realm="HealthGuard AI"'}
            )
        return None

    @app.route('/')
    def index():
        return render_template('index.html')

    @app.route('/api/status')
    def get_status():
        with engine_lock:
            if engine_ref and hasattr(engine_ref, 'status'):
                return jsonify(engine_ref.status.to_dict())
            return jsonify({'error': 'Status not available'})

    @app.route('/api/events')
    def get_events():
        with engine_lock:
            if engine_ref and hasattr(engine_ref, 'status'):
                return jsonify({
                    'active': [e.to_dict() for e in engine_ref.status.active_events],
                    'history': engine_ref.status.event_history[-10:]
                })
            return jsonify({'error': 'Events not available'})

    def generate_frames():
        last_frame_count = -1
        while True:
            frame_copy = None
            with engine_lock:
                if engine_ref is not None:
                    fc = getattr(engine_ref, 'frame_count', 0)
                    frm = getattr(engine_ref, 'latest_frame', None)
                    if frm is not None and fc != last_frame_count:
                        last_frame_count = fc
                        frame_copy = frm.copy()
            if frame_copy is not None:
                ret, buffer = cv2.imencode('.jpg', frame_copy, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                if ret:
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
            time.sleep(0.02)

    @app.route('/api/video_feed')
    def video_feed():
        return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

    @app.route('/api/settings', methods=['GET', 'POST'])
    def settings_api():
        if request.method == 'GET':
            with engine_lock:
                safe_zones = []
                if engine_ref and hasattr(engine_ref, 'environment_analyzer'):
                    safe_zones = list(engine_ref.environment_analyzer.safe_zones)

                camera_src = app_config.CAMERA_SOURCE
                if engine_ref and hasattr(engine_ref, 'camera') and engine_ref.camera is not None:
                    camera_src = getattr(engine_ref.camera, 'configured_source', engine_ref.camera.source)

                return jsonify({
                    'immobility_timeout': float(getattr(app_config, 'USER_IMMOBILITY_TIMEOUT', 10.0)),
                    'sound_enabled': getattr(app_config, 'SOUND_ALERT_ENABLED', True),
                    'ntfy_topic': getattr(app_config, 'NTFY_TOPIC', ''),
                    'safe_zones': safe_zones,
                    'camera_source': camera_src,
                    'privacy_mode': getattr(app_config, 'PRIVACY_MODE', False),
                    'demo_mode': getattr(app_config, 'DEMO_MODE', False),
                    'patient_name': getattr(app_config, 'PATIENT_NAME', ''),
                    'patient_age': getattr(app_config, 'PATIENT_AGE', ''),
                    'emergency_phone': getattr(app_config, 'EMERGENCY_PHONE', ''),
                    'receiver_email': getattr(app_config, 'RECEIVER_EMAIL', ''),
                    'smtp_user': getattr(app_config, 'SMTP_USER', ''),
                    'smtp_pass': '',
                    'smtp_pass_set': bool(getattr(app_config, 'SMTP_PASS', '')),
                })

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data:
            return jsonify({'error': 'No data'}), 400

        if 'immobility_timeout' in data:
            try:
                val = float(data['immobility_timeout'])
                if not math.isfinite(val) or val <= 0:
                    return jsonify({'error': 'immobility_timeout must be a positive finite number'}), 400
            except (TypeError, ValueError):
                return jsonify({'error': 'Invalid immobility_timeout'}), 400
            with engine_lock:
                app_config.apply_immobility_timeout(val)

        new_cam_src = None
        camera_obj = None
        with engine_lock:
            if 'demo_mode' in data:
                app_config.set_demo_mode(bool(data['demo_mode']))
                if engine_ref:
                    engine_ref.trigger_demo_event('reset')

            if 'sound_enabled' in data:
                app_config.SOUND_ALERT_ENABLED = bool(data['sound_enabled'])
            if 'ntfy_topic' in data:
                app_config.NTFY_TOPIC = str(data['ntfy_topic'] or '').strip()
            if 'safe_zones' in data and isinstance(data['safe_zones'], list):
                if engine_ref and hasattr(engine_ref, 'environment_analyzer'):
                    engine_ref.environment_analyzer.set_safe_zones(data['safe_zones'])
            if 'privacy_mode' in data:
                app_config.PRIVACY_MODE = bool(data['privacy_mode'])
            if 'patient_name' in data:
                app_config.PATIENT_NAME = str(data['patient_name'] or '')
            if 'patient_age' in data:
                app_config.PATIENT_AGE = str(data['patient_age'] or '')
            if 'emergency_phone' in data:
                app_config.EMERGENCY_PHONE = str(data['emergency_phone'] or '')
            if 'receiver_email' in data:
                app_config.RECEIVER_EMAIL = str(data['receiver_email'] or '').strip()
            if 'smtp_user' in data:
                app_config.SMTP_USER = str(data['smtp_user'] or '').strip()
            if data.get('clear_smtp_pass'):
                app_config.SMTP_PASS = ''
            elif data.get('smtp_pass'):
                app_config.SMTP_PASS = str(data['smtp_pass'])

            if 'camera_source' in data and engine_ref and hasattr(engine_ref, 'camera') and engine_ref.camera is not None:
                raw_src = str(data['camera_source']).strip()
                if raw_src != "":
                    parsed_src = int(raw_src) if raw_src.isdigit() else raw_src
                    current_cfg = getattr(engine_ref.camera, 'configured_source', engine_ref.camera.source)
                    if current_cfg != parsed_src or engine_ref.camera.active_source != parsed_src:
                        new_cam_src = parsed_src
                        camera_obj = engine_ref.camera

        # Kết nối lại camera NGOÀI engine_lock để không làm treo video stream / status API
        camera_warning = ""
        if new_cam_src is not None and camera_obj is not None:
            camera_obj.source = new_cam_src
            camera_obj.configured_source = new_cam_src
            camera_obj.connect(allow_fallback=True)
            camera_warning = getattr(camera_obj, 'last_error', '')
            app_config.CAMERA_SOURCE = camera_obj.configured_source
            with engine_lock:
                if hasattr(engine_ref, 'frame_buffer'):
                    engine_ref.frame_buffer.clear()
                if hasattr(engine_ref, 'environment_analyzer'):
                    engine_ref.environment_analyzer.clear_furniture_cache()

        try:
            app_config.save_user_settings()
        except Exception as e:
            logging.getLogger(__name__).error(f"Lỗi lưu user_settings: {e}")

        active_cam = app_config.CAMERA_SOURCE
        if engine_ref and hasattr(engine_ref, 'camera') and engine_ref.camera is not None:
            active_cam = getattr(engine_ref.camera, 'active_source', active_cam)

        return jsonify({
            'status': 'ok',
            'demo_mode': getattr(app_config, 'DEMO_MODE', False),
            'active_camera_source': active_cam,
            'camera_warning': camera_warning
        })

    @app.route('/api/demo_trigger', methods=['POST'])
    def demo_trigger():
        data = request.get_json(silent=True) or {}
        ev_type = data.get('event_type', '')
        if engine_ref and hasattr(engine_ref, 'trigger_demo_event'):
            engine_ref.trigger_demo_event(ev_type)
            return jsonify({'status': 'ok', 'triggered': ev_type})
        return jsonify({'error': 'Engine not available'}), 400

    @app.route('/api/records')
    def get_records():
        records_dir = os.path.join(app_config.BASE_DIR, 'static', 'records')
        if not os.path.exists(records_dir):
            return jsonify([])
        files = [f for f in os.listdir(records_dir) if f.endswith('.mp4')]
        files.sort(reverse=True)
        return jsonify([f"/static/records/{f}" for f in files])

    @app.route('/api/stats')
    def get_stats():
        return jsonify(db_mod.get_weekly_stats())

    def _safe_csv_cell(val) -> str:
        s = str(val if val is not None else '')
        if s and s[0] in ('=', '+', '-', '@', '\t', '\r'):
            return "'" + s
        return s

    @app.route('/api/export_csv')
    def export_csv():
        rows = db_mod.get_all_events_for_export()

        si = io.StringIO()
        si.write('\ufeff')
        cw = csv.writer(si)
        cw.writerow(['Thời gian', 'Loại Sự Cố', 'Mức Độ', 'Độ Tin Cậy', 'Mô Tả Chi Tiết'])

        for r in rows:
            ts, ev_type, sev, conf, desc = r
            if hasattr(db_mod, 'format_timestamp'):
                dt_str = db_mod.format_timestamp(ts, '%Y-%m-%d %H:%M:%S')
            else:
                dt_str = datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
            cw.writerow([
                dt_str,
                _safe_csv_cell(str(ev_type).upper()),
                _safe_csv_cell(str(sev).upper()),
                f"{conf * 100:.1f}%",
                _safe_csv_cell(desc),
            ])

        output = si.getvalue()
        return Response(
            output,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": (
                    'attachment; filename="bao_cao_y_te_dot_quy.csv"; '
                    "filename*=UTF-8''bao_cao_y_te_%C4%91%E1%BB%99t_qu%E1%BB%B5.csv"
                )
            }
        )

    return app
