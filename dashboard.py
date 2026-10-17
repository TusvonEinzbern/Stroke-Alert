from flask import Flask, render_template, Response, jsonify
import cv2
import threading
import time

def create_app(engine_ref):
    """
    Creates and configures the Flask application for the dashboard.
    engine_ref: Reference to the StrokeRiskEngine instance for data access.
    """
    app = Flask(__name__)
    lock = threading.Lock()

    @app.route('/')
    def index():
        return render_template('index.html')

    @app.route('/api/status')
    def get_status():
        with lock:
            if engine_ref and hasattr(engine_ref, 'status'):
                return jsonify(engine_ref.status.to_dict())
            return jsonify({'error': 'Status not available'})

    @app.route('/api/events')
    def get_events():
        with lock:
            if engine_ref and hasattr(engine_ref, 'status'):
                # Return active events and history
                return jsonify({
                    'active': [e.to_dict() for e in engine_ref.status.active_events],
                    'history': engine_ref.status.event_history[-10:] # recent 10
                })
            return jsonify({'error': 'Events not available'})

    def generate_frames():
        last_frame_id = None
        while True:
            frame_ref = getattr(engine_ref, 'latest_frame', None) if engine_ref else None
            # Chỉ encode khi engine đã sinh frame mới (tránh encode lặp lại cùng 1 khung hình)
            if frame_ref is not None and id(frame_ref) != last_frame_id:
                last_frame_id = id(frame_ref)
                ret, buffer = cv2.imencode('.jpg', frame_ref, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                if ret:
                    frame = buffer.tobytes()
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
            time.sleep(0.02)  # Max ~50fps for smooth dashboard stream

    @app.route('/api/video_feed')
    def video_feed():
        return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

    import config as app_config
    import database
    from flask import request

    @app.route('/api/settings', methods=['GET', 'POST'])
    def settings_api():
        with lock:
            if request.method == 'GET':
                safe_zones = []
                if engine_ref and hasattr(engine_ref, 'env_analyzer'):
                    safe_zones = engine_ref.env_analyzer.safe_zones
                
                camera_src = ""
                if engine_ref and hasattr(engine_ref, 'camera'):
                    camera_src = engine_ref.camera.source

                return jsonify({
                    'immobility_timeout': next((s for s, lvl in app_config.IMMOBILITY_SEVERITY_STEPS if lvl == 'high'), app_config.IMMOBILITY_SEVERITY_STEPS[-1][0]),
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
                    'smtp_pass': getattr(app_config, 'SMTP_PASS', '')
                })
                
            elif request.method == 'POST':
                data = request.json
                if not data:
                    return jsonify({'error': 'No data'})
                
                if 'demo_mode' in data:
                    app_config.set_demo_mode(bool(data['demo_mode']))
                    if engine_ref:
                        engine_ref.trigger_demo_event('reset')

                if 'immobility_timeout' in data and not getattr(app_config, 'DEMO_MODE', False):
                    val = float(data['immobility_timeout'])
                    app_config.IMMOBILITY_SEVERITY_STEPS = [
                        (val * 0.3, "low"),
                        (val * 0.6, "medium"),
                        (val * 1.0, "high"),
                        (val * 1.5, "critical"),
                    ]
                if 'sound_enabled' in data:
                    app_config.SOUND_ALERT_ENABLED = bool(data['sound_enabled'])
                if 'ntfy_topic' in data:
                    app_config.NTFY_TOPIC = data['ntfy_topic']
                if 'safe_zones' in data:
                    if engine_ref and hasattr(engine_ref, 'env_analyzer'):
                        engine_ref.env_analyzer.set_safe_zones(data['safe_zones'])
                if 'privacy_mode' in data:
                    app_config.PRIVACY_MODE = bool(data['privacy_mode'])
                if 'patient_name' in data: app_config.PATIENT_NAME = data['patient_name']
                if 'patient_age' in data: app_config.PATIENT_AGE = data['patient_age']
                if 'emergency_phone' in data: app_config.EMERGENCY_PHONE = data['emergency_phone']
                if 'receiver_email' in data: app_config.RECEIVER_EMAIL = data['receiver_email']
                if 'smtp_user' in data: app_config.SMTP_USER = data['smtp_user']
                if 'smtp_pass' in data: app_config.SMTP_PASS = data['smtp_pass']

                camera_warning = ""
                if 'camera_source' in data:
                    if engine_ref and hasattr(engine_ref, 'camera'):
                        new_src = str(data['camera_source']).strip()
                        if new_src != "":
                            parsed_src = int(new_src) if new_src.isdigit() else new_src
                            if engine_ref.camera.active_source != parsed_src:
                                engine_ref.camera.source = parsed_src
                                engine_ref.camera.connect(allow_fallback=True)
                                camera_warning = getattr(engine_ref.camera, 'last_error', '')
                                active_src = engine_ref.camera.active_source
                                app_config.CAMERA_SOURCE = active_src
                                try:
                                    with open('config.py', 'r', encoding='utf-8') as f:
                                        content = f.read()
                                    import re
                                    if isinstance(active_src, int):
                                        content = re.sub(r'CAMERA_SOURCE\s*=\s*.*', f'CAMERA_SOURCE = {active_src}', content)
                                    else:
                                        content = re.sub(r'CAMERA_SOURCE\s*=\s*.*', f'CAMERA_SOURCE = "{active_src}"', content)
                                    with open('config.py', 'w', encoding='utf-8') as f:
                                        f.write(content)
                                except Exception as e:
                                    print("Lỗi lưu config:", e)

                return jsonify({
                    'status': 'ok',
                    'demo_mode': getattr(app_config, 'DEMO_MODE', False),
                    'active_camera_source': getattr(engine_ref.camera, 'active_source', app_config.CAMERA_SOURCE) if (engine_ref and hasattr(engine_ref, 'camera')) else app_config.CAMERA_SOURCE,
                    'camera_warning': camera_warning
                })

    @app.route('/api/demo_trigger', methods=['POST'])
    def demo_trigger():
        with lock:
            data = request.json or {}
            ev_type = data.get('event_type', '')
            if engine_ref and hasattr(engine_ref, 'trigger_demo_event'):
                engine_ref.trigger_demo_event(ev_type)
                return jsonify({'status': 'ok', 'triggered': ev_type})
            return jsonify({'error': 'Engine not available'}), 400

    @app.route('/api/heartbeat', methods=['POST'])
    def heartbeat():
        import time
        if engine_ref:
            engine_ref.last_heartbeat = time.time()
        return jsonify({"status": "ok"})

    
    @app.route('/api/records')
    def get_records():
        import os
        records_dir = 'static/records'
        if not os.path.exists(records_dir):
            return jsonify([])
        files = [f for f in os.listdir(records_dir) if f.endswith('.mp4')]
        files.sort(reverse=True)
        return jsonify([f"/static/records/{f}" for f in files])

    @app.route('/api/stats')
    def get_stats():
        import database as db_mod
        return jsonify(db_mod.get_weekly_stats())

    
    @app.route('/api/export_csv')
    def export_csv():
        import csv
        import io
        from datetime import datetime
        import database as db_mod
        
        rows = db_mod.get_all_events_for_export()
        
        si = io.StringIO()
        # UTF-8 with BOM so Excel opens it with correct Vietnamese encoding
        si.write('\ufeff')
        cw = csv.writer(si)
        cw.writerow(['Thời gian', 'Loại Sự Cố', 'Mức Độ', 'Độ Tin Cậy', 'Mô Tả Chi Tiết'])
        
        for r in rows:
            ts, ev_type, sev, conf, desc = r
            dt_str = datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
            cw.writerow([dt_str, ev_type.upper(), sev.upper(), f"{conf*100:.1f}%", desc])
            
        output = si.getvalue()
        from flask import Response
        return Response(
            output,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment;filename=bao_cao_y_te_đột_quỵ.csv"}
        )

    return app
