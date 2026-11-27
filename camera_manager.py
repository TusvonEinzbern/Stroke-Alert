import cv2
import os
import time
import threading
import logging
import config

logger = logging.getLogger(__name__)


def _is_stream_url(src) -> bool:
    return isinstance(src, str) and src.strip().lower().startswith(("rtsp://", "http://", "https://"))


class CameraManager:
    """
    Quản lý kết nối với camera (webcam tích hợp, USB camera ngoài, file MP4 hoặc IP camera qua RTSP/HTTP).
    - Tự động thử nhiều backend (DirectShow, MSMF, Default) để tương thích mọi loại USB Camera ngoài.
    - Bảo vệ đồng bộ đa luồng bằng connect_lock và lock đọc frame.
    - Xóa frame cũ khi mất kết nối > 3s và tự động kết nối lại đúng nguồn cấu hình.
    """
    def __init__(self, source=None):
        initial_src = source if source is not None else config.CAMERA_SOURCE
        self.source = initial_src
        self.configured_source = initial_src
        self.active_source = initial_src
        self.cap = None
        self.latest_frame = None
        self.latest_success = False
        self.latest_frame_time = 0.0
        self.is_video_file = False
        self.file_fps = 30.0
        self.thread = None
        self.running = False
        self.lock = threading.Lock()
        self.connect_lock = threading.Lock()
        self._reconnecting = False
        self._released = False
        self.last_error = ""

    def _trigger_async_reconnect(self):
        with self.lock:
            if self._reconnecting or not self.running:
                return
            self._reconnecting = True

        def _worker():
            try:
                self.connect(allow_fallback=True, _from_reconnect=True)
            finally:
                with self.lock:
                    self._reconnecting = False

        threading.Thread(target=_worker, daemon=True).start()

    def _grab_loop(self):
        """Vòng lặp đọc khung hình liên tục trong luồng nền để tránh nghẽn I/O."""
        is_stream_url = _is_stream_url(self.active_source)
        is_file = isinstance(self.active_source, str) and not is_stream_url
        frame_interval = (1.0 / max(1.0, min(self.file_fps, 60.0))) if is_file else 0.002
        last_good_time = time.time()

        while self.running:
            loop_start = time.time()
            cap = self.cap
            if cap is None or not cap.isOpened():
                time.sleep(0.05)
                continue

            ret, frame = cap.read()
            if not ret and is_file:
                # Vòng lặp cho video file mô phỏng (.mp4)
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = cap.read()

            if ret and frame is not None and frame.size > 0:
                last_good_time = time.time()
                h, w = frame.shape[:2]
                if w > config.CAMERA_WIDTH:
                    new_h = int(h * (config.CAMERA_WIDTH / w))
                    frame = cv2.resize(frame, (config.CAMERA_WIDTH, new_h))
                with self.lock:
                    self.latest_success = True
                    self.latest_frame = frame
                    self.latest_frame_time = last_good_time
            else:
                if (time.time() - last_good_time) > 3.0:
                    with self.lock:
                        self.latest_success = False
                        self.latest_frame = None
                    logger.warning(f"Mất tín hiệu từ nguồn camera {self.active_source}, đang kết nối lại...")
                    self._trigger_async_reconnect()
                    break

            elapsed = time.time() - loop_start
            sleep_for = frame_interval - elapsed
            if sleep_for > 0:
                time.sleep(sleep_for)

    def _try_open_single(self, src):
        """Thử mở một nguồn camera cụ thể với nhiều backend và đọc kiểm tra 1 frame thực tế."""
        is_url = _is_stream_url(src)
        if isinstance(src, str) and not is_url and not os.path.exists(src):
            return None, None
        if isinstance(src, int):
            backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]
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
                if not is_url and isinstance(src, int):
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
                    cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)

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

    def connect(self, allow_fallback: bool = True, _from_reconnect: bool = False) -> bool:
        """Mở kết nối camera và khởi chạy luồng đọc (an toàn đa luồng)."""
        with self.connect_lock:
            if _from_reconnect and self._released:
                return False
            self._released = False
            self.running = False
            if self.thread is not None and self.thread.is_alive() and threading.current_thread() is not self.thread:
                self.thread.join(timeout=1.0)

            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None

            raw_src = self.configured_source if self.configured_source is not None else self.source
            src = int(raw_src) if str(raw_src).strip().isdigit() else str(raw_src).strip()
            self.configured_source = src
            self.source = src

            is_file_source = isinstance(src, str) and not _is_stream_url(src)

            candidates = [src]
            if isinstance(src, int) and src >= 1:
                for alt in (1, 2, 3):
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

            # Nếu không mở được nguồn ngoài (không phải file cục bộ), tạm fallback về webcam (0)
            if opened_cap is None and allow_fallback and src != 0 and not is_file_source:
                logger.warning(f"Không mở được nguồn camera '{src}' (đã thử {candidates}). Tự động giữ webcam mặc định (0).")
                self.last_error = (
                    f"Không tìm thấy tín hiệu từ camera '{src}' (chưa kết nối hoặc đang bị ứng dụng khác chiếm). "
                    "Hệ thống đã tạm giữ Webcam tích hợp (0)."
                )
                cap, frame = self._try_open_single(0)
                if cap is not None and frame is not None:
                    opened_cap = cap
                    first_frame = frame
                    chosen_src = 0
            elif opened_cap is not None:
                if chosen_src != src:
                    self.last_error = f"Đã tự động dò thấy Camera ngoài tại cổng số {chosen_src} (thay cho cổng {src})."
                else:
                    self.last_error = ""

            if opened_cap is None:
                with self.lock:
                    self.latest_success = False
                    self.latest_frame = None
                self.last_error = f"Không thể mở nguồn camera '{src}'."
                return False

            self.cap = opened_cap
            self.active_source = chosen_src

            is_url = _is_stream_url(chosen_src)
            self.is_video_file = isinstance(chosen_src, str) and not is_url
            raw_fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0.0)
            self.file_fps = raw_fps if 1.0 <= raw_fps <= 120.0 else 30.0

            with self.lock:
                self.latest_success = True
                self.latest_frame = first_frame
                self.latest_frame_time = time.time()

            self.running = True
            self.thread = threading.Thread(target=self._grab_loop, daemon=True)
            self.thread.start()
            logger.info(f"Đã kết nối thành công Camera tại nguồn: {self.active_source}")
            return True

    def read_frame(self) -> tuple:
        """
        Đọc frame mới nhất tức thì từ luồng nền (không bao giờ gọi cap.read trực tiếp).
        Returns: (success_bool, frame_array)
        """
        if self._released or self._reconnecting or self.connect_lock.locked():
            return False, None

        if not self.is_opened():
            if not self.reconnect():
                return False, None

        with self.lock:
            if (
                self.latest_frame is not None
                and self.latest_success
                and (time.time() - self.latest_frame_time) <= 3.0
            ):
                return True, self.latest_frame.copy()

        return False, None

    get_frame = read_frame

    def release(self):
        """Giải phóng camera và đóng luồng nền."""
        with self.connect_lock:
            self._released = True
            self.running = False
            if self.thread is not None and self.thread.is_alive() and threading.current_thread() is not self.thread:
                self.thread.join(timeout=1.0)
            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None
            with self.lock:
                self.latest_success = False
                self.latest_frame = None

    def is_opened(self) -> bool:
        """Kiểm tra trạng thái kết nối."""
        return self.cap is not None and self.cap.isOpened()

    def reconnect(self) -> bool:
        """Thử kết nối lại khi mất kết nối (tối đa 3 lần)."""
        for _ in range(3):
            if self._released:
                return False
            time.sleep(0.5)
            if self._released:
                return False
            if self.connect(allow_fallback=True):
                return True
        return False

    def get_info(self) -> dict:
        """Lấy thông tin của camera hiện tại."""
        with self.connect_lock:
            cap = self.cap
            if cap is None:
                return {"status": "disconnected"}
            try:
                if not cap.isOpened():
                    return {"status": "disconnected"}
                return {
                    "source": self.active_source,
                    "configured_source": self.configured_source,
                    "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                    "fps": int(cap.get(cv2.CAP_PROP_FPS)),
                    "status": "connected"
                }
            except Exception:
                return {"status": "disconnected"}
