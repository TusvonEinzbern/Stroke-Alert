import cv2
import time
import threading
import config

class CameraManager:
    """
    Quản lý kết nối với camera (webcam hoặc IP camera qua RTSP).
    Tích hợp luồng đọc đa luồng (Threaded Frame Grabber) để đạt FPS tối đa.
    """
    def __init__(self, source=None):
        self.source = source if source is not None else config.CAMERA_SOURCE
        self.cap = None
        self.latest_frame = None
        self.latest_success = False
        self.thread = None
        self.running = False
        self.lock = threading.Lock()

    def _grab_loop(self):
        """Vòng lặp đọc khung hình liên tục trong luồng nền để tránh nghẽn I/O."""
        while self.running:
            if self.cap is None or not self.cap.isOpened():
                time.sleep(0.05)
                continue
                
            ret, frame = self.cap.read()
            if not ret and isinstance(self.source, str):
                # Vòng lặp cho video file mô phỏng
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()
                
            with self.lock:
                self.latest_success = ret
                if ret and frame is not None:
                    self.latest_frame = frame
                    
            time.sleep(0.005)

    def connect(self) -> bool:
        """Mở kết nối camera và khởi chạy luồng đọc."""
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=0.5)

        if self.cap is not None:
            self.cap.release()
            
        src = int(self.source) if str(self.source).isdigit() else self.source
        if isinstance(src, int):
            self.cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)
        else:
            self.cap = cv2.VideoCapture(src)
            
        if not self.cap.isOpened():
            return False
            
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
        self.cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)
        
        # Đọc thử 1 frame mồi
        ret, frame = self.cap.read()
        with self.lock:
            self.latest_success = ret
            self.latest_frame = frame
            
        # Kích hoạt luồng chạy ngầm
        self.running = True
        self.thread = threading.Thread(target=self._grab_loop, daemon=True)
        self.thread.start()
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
        for attempt in range(3):
            time.sleep(1.0)
            if self.connect():
                return True
        return False

    def get_info(self) -> dict:
        """Lấy thông tin của camera hiện tại."""
        if not self.is_opened():
            return {"status": "disconnected"}
            
        return {
            "source": self.source,
            "width": int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fps": int(self.cap.get(cv2.CAP_PROP_FPS)),
            "status": "connected"
        }
