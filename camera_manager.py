import cv2
import time
import threading
import logging
import config

logger = logging.getLogger(__name__)


class CameraManager:
    """
    Quản lý kết nối với camera (webcam tích hợp, USB camera ngoài hoặc IP camera qua RTSP/HTTP).
    - Tự động thử nhiều backend (DirectShow, MSMF, Default) để tương thích mọi loại USB Camera ngoài.
    - Tự động bỏ qua cảm biến hồng ngoại (IR Camera trên laptop Acer/Dell/HP thường chiếm index 1)
      để dò sang index 2, 3 khi người dùng chọn camera ngoài.
    - Tự động fallback về camera 0 nếu camera ngoài chưa cắm hoặc bị rút ra, không làm treo hệ thống.
    """
    def __init__(self, source=None):
        self.source = source if source is not None else config.CAMERA_SOURCE
        self.active_source = self.source
        self.cap = None
        self.latest_frame = None
        self.latest_success = False
        self.thread = None
        self.running = False
        self.lock = threading.Lock()
        self.last_error = ""

    def _grab_loop(self):
        """Vòng lặp đọc khung hình liên tục trong luồng nền để tránh nghẽn I/O."""
        fail_streak = 0
        is_stream_url = isinstance(self.active_source, str) and (
            self.active_source.startswith("rtsp://") or self.active_source.startswith("http://") or self.active_source.startswith("https://")
        )
        while self.running:
            if self.cap is None or not self.cap.isOpened():
                time.sleep(0.05)
                continue

            ret, frame = self.cap.read()
            if not ret and isinstance(self.active_source, str) and not is_stream_url:
                # Vòng lặp cho video file mô phỏng (.mp4)
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()

            if ret and frame is not None and frame.size > 0:
                fail_streak = 0
                # Thu nhỏ frame RTSP HD (1280x720) về kích thước chuẩn để MediaPipe đạt FPS tối đa
                h, w = frame.shape[:2]
                if w > config.CAMERA_WIDTH:
                    new_h = int(h * (config.CAMERA_WIDTH / w))
                    frame = cv2.resize(frame, (config.CAMERA_WIDTH, new_h))
                with self.lock:
                    self.latest_success = True
                    self.latest_frame = frame
            else:
                fail_streak += 1
                # Nếu camera ngoài mất kết nối lâu (> 150 lần) -> thử kết nối lại hoặc lùi về cam 0
                if fail_streak > 150 and self.active_source != 0:
                    logger.warning(f"Mất tín hiệu từ nguồn camera {self.active_source}, đang kết nối lại...")
                    threading.Thread(target=self.connect, daemon=True).start()
                    break

            time.sleep(0.002)

    def _try_open_single(self, src):
        """Thử mở một nguồn camera cụ thể với nhiều backend và đọc kiểm tra 1 frame thực tế."""
        is_url = isinstance(src, str) and (src.startswith("rtsp://") or src.startswith("http://") or src.startswith("https://"))
        if isinstance(src, int):
            backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY]
        else:
            backends = [cv2.CAP_FFMPEG, cv2.CAP_ANY]

        for backend in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(src, backend)
                if not cap or not cap.isOpened():
                    if cap:
                        cap.release()
                    continue

                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                if not is_url:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
                    cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)

                # Đọc thử vài frame đầu
                for _ in range(5):
                    ret, frame = cap.read()
                    if ret and frame is not None and frame.size > 0:
                        h, w = frame.shape[:2]
                        if w > config.CAMERA_WIDTH:
                            new_h = int(h * (config.CAMERA_WIDTH / w))
                            frame = cv2.resize(frame, (config.CAMERA_WIDTH, new_h))
                        return cap, frame
                    time.sleep(0.05)

                cap.release()
            except Exception:
                if cap:
                    cap.release()
        return None, None

    def connect(self, allow_fallback: bool = True) -> bool:
        """Mở kết nối camera và khởi chạy luồng đọc."""
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=0.5)

        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

        raw_src = self.source
        src = int(raw_src) if str(raw_src).strip().isdigit() else str(raw_src).strip()

        # Danh sách ứng viên cần thử:
        # Nếu chọn 1 (camera ngoài), thử cổng USB 1, 2, 3 VÀ tự động thử luồng RTSP của Camera AOC Wi-Fi trong mạng!
        candidates = [src]
        if isinstance(src, int) and src >= 1:
            for alt in (1, 2, 3, "rtsp://admin:admin123456@192.168.100.249:8554/profile0"):
                if alt not in candidates:
                    candidates.append(alt)

        opened_cap = None
        first_frame = None
        chosen_src = src

        for cand in candidates:
            cap, frame = self._try_open_single(cand)
            if cap is not None and frame is not None:
                opened_cap = cap
                first_frame = frame
                chosen_src = cand
                break

        # Nếu không tìm thấy camera ngoài, tự động lùi về webcam tích hợp (0) để không treo hệ thống
        if opened_cap is None and allow_fallback and src != 0:
            logger.warning(f"Không mở được nguồn camera '{src}' (đã thử {candidates}). Tự động giữ webcam mặc định (0).")
            self.last_error = f"Không tìm thấy tín hiệu từ camera '{src}' (Windows chưa nhận USB Camera ngoài hoặc đang bị ứng dụng khác chiếm). Hệ thống đã tự giữ Webcam tích hợp (0)."
            cap, frame = self._try_open_single(0)
            if cap is not None and frame is not None:
                opened_cap = cap
                first_frame = frame
                chosen_src = 0
                self.source = 0
        else:
            if opened_cap is not None:
                if chosen_src != src:
                    self.last_error = f"Đã tự động dò thấy Camera ngoài tại cổng số {chosen_src} (do cổng {src} là cảm biến hồng ngoại IR của máy)."
                else:
                    self.last_error = ""
                self.source = chosen_src

        if opened_cap is None:
            self.last_error = f"Không thể mở nguồn camera '{src}'."
            return False

        self.cap = opened_cap
        self.active_source = chosen_src
        with self.lock:
            self.latest_success = True
            self.latest_frame = first_frame

        self.running = True
        self.thread = threading.Thread(target=self._grab_loop, daemon=True)
        self.thread.start()
        logger.info(f"Đã kết nối thành công Camera tại nguồn: {self.active_source}")
        return True

    def read_frame(self) -> tuple:
        """
        Đọc frame mới nhất tức thì (Zero-latency read).
        Returns: (success_bool, frame_array)
        """
        if not self.is_opened():
            if not self.reconnect():
                return False, None

        with self.lock:
            if self.latest_frame is not None:
                return self.latest_success, self.latest_frame.copy()

        success, frame = self.cap.read()
        return success, frame if success else None

    def release(self):
        """Giải phóng camera và đóng luồng nền."""
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=0.5)
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def is_opened(self) -> bool:
        """Kiểm tra trạng thái kết nối."""
        return self.cap is not None and self.cap.isOpened()

    def reconnect(self) -> bool:
        """Thử kết nối lại khi mất kết nối (tối đa 3 lần)."""
        for _ in range(3):
            time.sleep(0.5)
            if self.connect(allow_fallback=True):
                return True
        return False

    def get_info(self) -> dict:
        """Lấy thông tin của camera hiện tại."""
        if not self.is_opened():
            return {"status": "disconnected"}

        return {
            "source": self.active_source,
            "width": int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fps": int(self.cap.get(cv2.CAP_PROP_FPS)),
            "status": "connected"
        }
