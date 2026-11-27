# HealthGuard AI — Hệ Thống Phát Hiện Sớm Nguy Cơ Đột Quỵ Qua Camera

**HealthGuard AI** là hệ thống thị giác máy tính xử lý cục bộ theo thời gian thực (Edge AI) giúp phát hiện sớm hai dấu hiệu nguy hiểm nhất của đột quỵ và tai nạn sinh hoạt ở người cao tuổi tại nhà: **té ngã đột ngột không thể tự đứng dậy** và **nằm bất động kéo dài bất thường ngoài khu vực giường ngủ**.

Dự án được hoàn thiện toàn diện theo chuẩn đồ án học phần **Nhập môn Kỹ thuật Điện tử – Viễn thông (Trường Điện – Điện tử, Đại học Bách khoa Hà Nội)**.

---

## 1. Hồ Sơ Bảo Vệ & Tài Liệu Chuẩn Học Phần

Toàn bộ tài liệu báo cáo, slide bảo vệ, bảng số liệu kiểm thử Excel, video thực nghiệm và bảng đối chiếu tiêu chuẩn môn học đã được đóng gói đầy đủ trong dự án:

- **Báo cáo kỹ thuật hoàn chỉnh (PDF & LaTeX):**
  - PDF biên dịch chuẩn in ấn: [`report/bao_cao_san_pham.pdf`](report/bao_cao_san_pham.pdf)
  - Mã nguồn LaTeX gốc: [`bao_cao_san_pham.tex`](bao_cao_san_pham.tex) và [`report/bao_cao_san_pham.tex`](report/bao_cao_san_pham.tex)
  - Gói nén biên dịch Overleaf: [`report/Overleaf_Report_HealthGuard.zip`](report/Overleaf_Report_HealthGuard.zip)
- **Slide thuyết trình bảo vệ đồ án (PowerPoint OOXML 28 slides):**
  - [`report/HealthGuard_AI_Defense.pptx`](report/HealthGuard_AI_Defense.pptx) (gồm đủ 8 phần `I` $\rightarrow$ `VIII`, 10 bảng dữ liệu, sơ đồ khối phân biệt nguồn/dữ liệu, 5 ảnh thực nghiệm và nhúng video demo)
- **Bảng kiểm tra test thử 25 phép đo (5 trường hợp $\times$ 5 lần đo) & Script tái lập:**
  - Script chạy thực nghiệm tự động: [`scripts/run_experiments.py`](scripts/run_experiments.py)
  - Bảng Excel chuẩn môn học: [`report/Bang_kiem_tra_test_thu_HealthGuard.xlsx`](report/Bang_kiem_tra_test_thu_HealthGuard.xlsx)
  - Dữ liệu CSV đối chiếu Ground Truth & Baseline: [`report/experiment_results.csv`](report/experiment_results.csv)
- **Video thực nghiệm End-to-End có lớp phủ khung xương & HUD cảnh báo:**
  - [`report/demo_end_to_end.mp4`](report/demo_end_to_end.mp4)
- **Bảng đối chiếu tiêu chuẩn học phần Nhập môn Kỹ thuật:**
  - [`COURSE_STANDARDS_MAPPING.md`](COURSE_STANDARDS_MAPPING.md)

---

## 2. Kiến Trúc Kỹ Thuật & Tính Năng Cốt Lõi

1. **Chuẩn hóa sinh trắc học bất biến khoảng cách ($L$-normalization) — `pose_estimator.py`:**
   - Sử dụng **Google MediaPipe Pose Landmarker (`pose_landmarker_full.task`)** trích xuất 33 điểm khớp cơ thể ở tốc độ 21–33 FPS trên CPU.
   - Mọi đại lượng vận tốc rơi ($L/\text{s}$) và độ dịch chuyển bất động ($d_L$) đều được chuẩn hóa theo chiều dài chuỗi xương thực tế $L = d_{\text{head}} + d_{\text{torso}} + \max(d_{\text{leg}})$, kèm cơ chế nội suy khi khuất hông ở góc quay gần.
2. **Máy trạng thái phát hiện té ngã 4 bước (FSM) — `fall_detector.py`:**
   - Chuyển trạng thái chặt chẽ: `STANDING` $\rightarrow$ `FALLING` $\rightarrow$ `ON_FLOOR` $\rightarrow$ `CONFIRMED_FALL` (chờ xác nhận `FALL_RECOVERY_TIMEOUT = 3.0s`), giúp loại bỏ hoàn toàn báo giả khi người dùng ngồi phịch nhanh xuống ghế hoặc tự đứng dậy sớm, đồng thời bắt được tình huống ngã khuất khỏi khung hình quá `5.0s`.
3. **Đếm bất động 4 bậc & Nâng cấp rủi ro hậu té ngã — `immobility_detector.py`, `stroke_risk_engine.py`:**
   - Đặt mỏ neo tọa độ (`anchor_keypoints`) khi người nằm trên sàn; nâng mức cảnh báo `low` (3s) $\rightarrow$ `medium` (6s) $\rightarrow$ `high` (10s) $\rightarrow$ `critical` (15s) nếu độ lệch trung bình $< 0,08 L$.
   - **Post-Fall Escalation:** Tự động nâng thêm 1 bậc nguy hiểm và cộng `+0.15` độ tin cậy nếu phát hiện nằm bất động trong vòng 300 giây ngay sau một cú ngã.
4. **Lọc vùng an toàn (`Safe Zone`) & Cử chỉ hủy chủ động — `environment_analyzer.py`:**
   - Kết hợp mô hình **EfficientDet-Lite0 (`efficientdet_lite0.tflite`)** nhận diện `bed/couch/bench` với vùng `Safe Zone` do người dùng khoanh trực tiếp trên giao diện (`data/safe_zones.json`) để không báo nhầm khi nằm ngủ.
   - Hỗ trợ cử chỉ **giơ 2 cổ tay cao hơn mũi trong 2 giây** hoặc **tự đứng thẳng trong 3 giây** để xóa cảnh báo.
5. **Giao diện Web Dashboard, Desktop App, Hộp đen MP4 & Cảnh báo đa kênh:**
   - Giao diện Web Flask (`dashboard.py`, cổng `5000`), Desktop Native (`webview_app.py`, `gui_app.py`), chế độ ẩn danh `Privacy Mode` (chỉ vẽ bộ xương trên nền đen), tự ghi clip hộp đen 150 frame (`static/records/incident_*.mp4`), lưu SQLite (`health_guard.db`), xuất báo cáo CSV tiếng Việt UTF-8 và bắn thông báo tức thì qua **Ntfy.sh** + **Gmail SMTP** (`alert_manager.py`).

---

## 3. Hướng Dẫn Cài Đặt & Vận Hành

### 3.1. Khởi chạy hệ thống giám sát
```powershell
# Chạy kèm Web Dashboard tại http://localhost:5000 (chế độ headless hoặc hiển thị cửa sổ)
d:\ASD\.venv\Scripts\python.exe main.py --dashboard --camera 0

# Khởi chạy ứng dụng Desktop tất cả trong một (WebView / CustomTkinter)
d:\ASD\.venv\Scripts\python.exe webview_app.py
d:\ASD\.venv\Scripts\python.exe gui_app.py
```

### 3.2. Tái lập bộ số liệu thực nghiệm 25 phép đo & Video Demo
```powershell
d:\ASD\.venv\Scripts\python.exe scripts/run_experiments.py --build-demo-video
```

### 3.3. Chạy bộ kiểm thử tự động (Unit Tests & 4-Tier E2E Verification Suite)
```powershell
# Chạy toàn bộ Unit & Integration Tests trong thư mục tests/
d:\ASD\.venv\Scripts\python.exe -m unittest discover -s d:\ASD\tests -v

# Chạy bộ kiểm thử End-to-End 4 tầng (66 tests kiểm tra từ Engine, API, UI tới PDF, PPTX, XLSX, MP4)
d:\ASD\.venv\Scripts\python.exe d:\ASD\tests_e2e\run_e2e.py --tier all
```
