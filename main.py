import argparse
import logging
import cv2
import threading
import json
import time

import config
from camera_manager import CameraManager
from stroke_risk_engine import StrokeRiskEngine


def setup_logging():
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL, logging.INFO),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(config.LOG_FILE, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )


def parse_args():
    parser = argparse.ArgumentParser(description="Hệ Thống Phát Hiện Đột Quỵ (Stroke Detection System)")
    parser.add_argument('--source', type=str, default=None,
                        help='Camera source (default: config.CAMERA_SOURCE)')
    parser.add_argument('--dashboard', action='store_true',
                        help='Enable web dashboard')
    parser.add_argument('--no-display', action='store_true',
                        help='Disable OpenCV window')
    parser.add_argument('--config', type=str,
                        help='Path to JSON config override (optional)')
    parser.add_argument('--safe-zones', type=str,
                        help='Path to JSON file with safe zone definitions')
    return parser.parse_args()


class SafeZoneDrawer:
    def __init__(self):
        self.drawing = False
        self.ix, self.iy = -1, -1
        self.zone = None

    def draw_rectangle(self, event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            self.drawing = True
            self.ix, self.iy = x, y
        elif event == cv2.EVENT_LBUTTONUP:
            self.drawing = False
            self.zone = (self.ix, self.iy, x, y)
            print(f"Safe zone recorded: {self.zone}")


def _apply_config_override(path: str, logger: logging.Logger):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            overrides = json.load(f)
        if not isinstance(overrides, dict):
            return
        for key, val in overrides.items():
            upper_key = key.upper()
            if key in ('immobility_timeout', 'IMMOBILITY_TIMEOUT', 'USER_IMMOBILITY_TIMEOUT'):
                config.apply_immobility_timeout(float(val))
            elif key in ('demo_mode', 'DEMO_MODE'):
                config.set_demo_mode(bool(val))
            elif key in ('camera_source', 'CAMERA_SOURCE'):
                config.CAMERA_SOURCE = config._parse_camera_source(val)
            elif hasattr(config, upper_key):
                setattr(config, upper_key, val)
            elif hasattr(config, key):
                setattr(config, key, val)
        logger.info(f"Loaded config overrides from {path}")
    except Exception as e:
        logger.error(f"Error loading config override {path}: {e}")


def main():
    setup_logging()
    logger = logging.getLogger(__name__)

    args = parse_args()

    if args.config:
        _apply_config_override(args.config, logger)

    # Load safe zones if provided (evaluated before EnvironmentAnalyzer init)
    if args.safe_zones:
        try:
            with open(args.safe_zones, 'r', encoding='utf-8') as f:
                zones = json.load(f)
                if isinstance(zones, list):
                    config.SAFE_ZONES = zones
                    logger.info(f"Loaded safe zones from {args.safe_zones}")
        except Exception as e:
            logger.error(f"Error loading safe zones: {e}")

    logger.info("=" * 50)
    logger.info("  KHỞI ĐỘNG HỆ THỐNG PHÁT HIỆN ĐỘT QUỴ")
    logger.info("  Stroke Detection System v1.0")
    logger.info("=" * 50)

    camera = None
    engine = None
    try:
        raw_source = args.source if args.source is not None else config.CAMERA_SOURCE
        source = config._parse_camera_source(raw_source)
        camera = CameraManager(source)
        if not camera.connect():
            logger.error("Không thể kết nối camera. Kiểm tra lại nguồn camera.")
            return
        logger.info(f"Camera info: {camera.get_info()}")

        engine = StrokeRiskEngine()
        engine.camera = camera
        logger.info("Đã khởi tạo StrokeRiskEngine thành công.")
    except Exception as e:
        logger.error(f"Failed to initialize components: {e}", exc_info=True)
        if camera:
            camera.release()
        return

    if args.dashboard:
        try:
            from dashboard import create_app
            app = create_app(engine)
            dashboard_thread = threading.Thread(
                target=app.run,
                kwargs={'host': config.DASHBOARD_HOST, 'port': config.DASHBOARD_PORT, 'use_reloader': False},
                daemon=True
            )
            dashboard_thread.start()
            logger.info(f"Dashboard started on {config.DASHBOARD_HOST}:{config.DASHBOARD_PORT}")
        except Exception as e:
            logger.error(f"Failed to start dashboard: {e}")

    window_name = "Stroke Detection System"
    drawer = None
    if not args.no_display:
        cv2.namedWindow(window_name)
        drawer = SafeZoneDrawer()
        cv2.setMouseCallback(window_name, drawer.draw_rectangle)

    frame_count = 0
    engine.status.is_running = True
    start_time = time.time()

    try:
        while True:
            ret, frame = camera.read_frame()
            if not ret or frame is None:
                engine.status.camera_connected = False
                logger.warning("Failed to grab frame.")
                time.sleep(0.1)
                continue

            engine.status.camera_connected = True
            frame_count += 1

            if frame_count % config.PROCESS_EVERY_N_FRAMES == 0:
                result = engine.process_frame(frame)
                annotated_frame = result.get('annotated_frame', frame)

                engine.status.uptime_seconds = time.time() - start_time
                engine.status.last_update = time.time()

                if not args.no_display:
                    display_frame = annotated_frame.copy()

                    if drawer and drawer.zone:
                        cv2.rectangle(display_frame,
                                      (drawer.zone[0], drawer.zone[1]),
                                      (drawer.zone[2], drawer.zone[3]),
                                      (0, 255, 0), 2)
                        cv2.putText(display_frame, "Safe Zone",
                                    (drawer.zone[0], drawer.zone[1] - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

                    cv2.imshow(window_name, display_frame)

            if not args.no_display:
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q'):
                    logger.info("Thoát theo yêu cầu người dùng.")
                    break
                elif key == ord('s'):
                    filename = f"snapshot_{int(time.time())}.jpg"
                    cv2.imwrite(filename, frame)
                    logger.info(f"Đã lưu ảnh: {filename}")
                elif key == ord('r'):
                    engine.reset()
                    logger.info("Đã reset toàn bộ detector.")
                elif key == ord('z'):
                    if drawer and drawer.zone:
                        h, w = frame.shape[:2]
                        x1, y1, x2, y2 = drawer.zone
                        normalized_zone = {
                            'x1': min(x1, x2) / w,
                            'y1': min(y1, y2) / h,
                            'x2': max(x1, x2) / w,
                            'y2': max(y1, y2) / h,
                            'label': 'user_defined'
                        }
                        zones = list(engine.environment_analyzer.safe_zones)
                        zones.append(normalized_zone)
                        engine.environment_analyzer.set_safe_zones(zones)
                        logger.info(f"Safe zone added: {normalized_zone}")
                        drawer.zone = None

    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
    except Exception as e:
        logger.error(f"Error in main loop: {e}", exc_info=True)
    finally:
        if engine:
            engine.shutdown()
        if camera:
            camera.release()
        if not args.no_display:
            cv2.destroyAllWindows()
        logger.info("System shutdown complete.")


if __name__ == "__main__":
    main()
