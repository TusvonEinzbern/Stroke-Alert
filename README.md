# 🏥 Hệ Thống Phát Hiện Nguy Cơ Đột Quỵ Qua Camera
> **Dự án sinh viên - Phân tích chuyển động người bằng Computer Vision**

[![Python Version](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)
[![MediaPipe](https://img.shields.io/badge/MediaPipe-Pose-orange.svg)](https://mediapipe.dev/)
[![OpenCV](https://img.shields.io/badge/OpenCV-Computer%20Vision-green.svg)](https://opencv.org/)
[![License](https://img.shields.io/badge/License-MIT-brightgreen.svg)](LICENSE)

---

## 📋 Giới Thiệu

Hệ thống **Phát Hiện Nguy Cơ Đột Quỵ Qua Camera** là một giải pháp thị giác máy tính (Computer Vision) ứng dụng trí tuệ nhân tạo, được nghiên cứu và phát triển dưới dạng đồ án sinh viên đại học. Hệ thống hướng đến mục tiêu giám sát an toàn tự động, phi xâm lấn (không cần bệnh nhân phải đeo cảm biến cơ thể), hỗ trợ chăm sóc người cao tuổi hoặc người có nguy cơ cao xảy ra tai biến mạch máu não / đột quỵ ngay tại nhà.

### Mục Tiêu Chính
- **Giám sát chuyển động liên tục**: Tự động theo dõi tư thế cơ thể qua webcam hoặc camera an ninh (IP Camera).
- **Phát hiện sớm dấu hiệu nguy cấp**: Nhận diện tức thời các biến cố nguy hiểm liên quan đến đột quỵ bao gồm: **Ngã đột ngột (Sudden Fall)**, **Co giật (Seizure)**, và **Bất động trên sàn nhà (Immobility on Floor)**.
- **Cảnh báo tức thời đa kênh**: Gửi thông báo khẩn cấp kèm hình ảnh hiện trường qua Telegram Bot, Email SMTP và phát âm thanh cảnh báo tại chỗ.
- **Giao diện quản lý trực quan**: Cung cấp Web Dashboard hiển thị luồng video thời gian thực, cấp độ rủi ro và lịch sử các sự kiện.

> [!NOTE]
> Đây là một **dự án học thuật của sinh viên** phục vụ mục đích nghiên cứu, học tập và trình diễn công nghệ. Hệ thống **không phải là thiết bị y tế thương mại** và không thay thế cho các chỉ định, chẩn đoán của bác sĩ chuyên khoa.

---

## 🏗️ Kiến Trúc Hệ Thống

Dưới đây là sơ đồ luồng dữ liệu và cấu trúc các module xử lý trong hệ thống:

```mermaid
flowchart TD
    Camera["📷 Nguồn Camera\n(Webcam / RTSP Stream)"] --> CameraManager["🎥 CameraManager\n(Quản lý kết nối & Auto-reconnect)"]
    CameraManager --> PoseEstimator["🦴 PoseEstimator\n(MediaPipe 33 Landmarks)"]
    
    PoseEstimator --> FallDetector["⚠️ FallDetector\n(Vận tốc rơi dọc & State Machine)"]
    PoseEstimator --> SeizureDetector["⚡ SeizureDetector\n(Phân tích tần số dao động)"]
    PoseEstimator --> ImmobilityDetector["🛑 ImmobilityDetector\n(Ngưỡng chuyển động & Timer)"]
    
    CameraManager -. Khung hình gốc .-> EnvironmentAnalyzer["🛋️ EnvironmentAnalyzer\n(Phát hiện giường, sofa & Safe Zones)"]
    
    FallDetector --> StrokeRiskEngine["🧠 StrokeRiskEngine\n(Tổng hợp rủi ro, lọc tín hiệu & Multi-signal Boost)"]
    SeizureDetector --> StrokeRiskEngine
    ImmobilityDetector --> StrokeRiskEngine
    EnvironmentAnalyzer --> StrokeRiskEngine
    
    StrokeRiskEngine --> AlertManager["🚨 AlertManager\n(Quản lý cảnh báo & Cooldown)"]
    StrokeRiskEngine --> Dashboard["📊 Web Dashboard\n(Flask MJPEG Stream & Status API)"]
    
    AlertManager --> Telegram["📱 Telegram Bot\n(Tin nhắn & Ảnh chụp)"]
    AlertManager --> Email["✉️ Email SMTP\n(Báo cáo đính kèm ảnh)"]
    AlertManager --> Sound["🔊 Âm thanh cảnh báo\n(Bíp cục bộ)"]
```

### Chi Tiết Các Module Thành Phần

1. **`CameraManager`**: Tiếp nhận luồng video đầu vào từ Webcam máy tính hoặc luồng RTSP của Camera IP mạng cục bộ. Đảm nhiệm cấu hình độ phân giải, FPS và cơ chế tự động kết nối lại (tối đa 3 lần) khi mất tín hiệu mạng.
2. **`PoseEstimator`**: Ứng dụng giải thuật Google MediaPipe Pose để trích xuất 33 điểm mốc cơ thể (landmarks) chuẩn hóa theo thời gian thực; tính toán tọa độ trọng tâm thân người (`torso_center`), chiều cao ước lượng (`body_height`) và góc nghiêng thân người (`body_angle`).
3. **`FallDetector`**: Bộ dò phát hiện ngã ngã dựa trên vận tốc rơi thẳng đứng của thân người và máy trạng thái hữu hạn nhiều giai đoạn.
4. **`SeizureDetector`**: Bộ dò co giật phân tích dao động tần số cao của các chi và phần đầu trong cửa sổ trượt thời gian.
5. **`ImmobilityDetector`**: Bộ dò phát hiện bất động đo lường vi chuyển động của toàn bộ cơ thể khi nạn nhân nằm ở vị trí sát sàn nhà trong khoảng thời gian kéo dài.
6. **`EnvironmentAnalyzer`**: Nhận diện bối cảnh không gian sống (vùng giường ngủ, ghế nằm, khu vực an toàn tùy chọn) để loại trừ các hành vi nằm ngủ tự nhiên.
7. **`StrokeRiskEngine`**: Bộ điều phối trung tâm; thu nhận các sự kiện, đánh giá độ tin cậy, tăng cường trọng số khi có đa tín hiệu đồng thời (`multi-signal boost`), xác định mức độ rủi ro tổng thể và vẽ giao diện HUD lên khung hình.
8. **`AlertManager`**: Điều phối gửi thông báo khẩn cấp không phong tỏa (non-blocking multithreading) qua Telegram, Email và âm thanh loa máy tính; tích hợp thời gian trễ chống spam (`cooldown`).
9. **`Dashboard`**: Ứng dụng Flask phục vụ giao diện Web giám sát thời gian thực với MJPEG streaming và các RESTful API trạng thái.

---

## 🔍 Thuật Toán Phát Hiện

### 1. Phát Hiện Ngã (Fall Detection)

- **Nguyên lý hoạt động**:
  - Hệ thống duy trì một hàng đợi trượt lưu trữ lịch sử chuyển động của 30 khung hình gần nhất.
  - Vận tốc rơi theo phương dọc ($v_y$) được tính bằng tốc độ thay đổi tọa độ Y của trọng tâm thân người (`torso_center`):
    $$v_y = \frac{y_{\text{torso}}(t) - y_{\text{torso}}(t - \Delta t)}{\Delta t}$$
  - Kết hợp với việc đo góc nghiêng thân người (`body_angle`) so với mặt phẳng ngang: khi người ngã, góc thân người chuyển biến nhanh chóng từ xấp xỉ $90^\circ$ (đứng thẳng) về dưới $45^\circ$ (nằm ngang).
  - Thuật toán sử dụng **Máy trạng thái hữu hạn (State Machine)** gồm 5 trạng thái:
    - `STANDING`: Trạng thái đứng/sinh hoạt bình thường.
    - `FALLING`: Kích hoạt khi $v_y > \text{FALL\_VELOCITY\_THRESHOLD}$ và $\text{body\_angle} < \text{FALL\_ANGLE\_THRESHOLD}$.
    - `ON_FLOOR`: Xác nhận khi người tiếp sàn và tỷ lệ chiều cao giảm mạnh ($\text{height\_ratio} < \text{FALL\_HEIGHT\_RATIO\_THRESHOLD}$).
    - `RECOVERED`: Nếu người tự đứng dậy trước khi hết thời gian chờ phục hồi.
    - `CONFIRMED_FALL`: Nếu người tiếp tục nằm sàn quá thời gian `FALL_RECOVERY_TIMEOUT` (3 giây) $\rightarrow$ Kích hoạt sự kiện nguy cấp `DetectionEvent(event_type='fall')`.
- **Tham số cốt lõi**:
  - `FALL_VELOCITY_THRESHOLD = 0.12`: Vận tốc rơi dọc tối thiểu (đơn vị chuẩn hóa / frame).
  - `FALL_ANGLE_THRESHOLD = 45.0`: Ngưỡng góc thân người (độ).
  - `FALL_HEIGHT_RATIO_THRESHOLD = 0.45`: Tỷ lệ co cụm chiều cao so với chiều cao tối đa khi đứng.
  - `FALL_RECOVERY_TIMEOUT = 3.0`: Thời gian chờ (giây) để phân biệt ngã thật với hành vi vấp nhẹ rồi tự đứng dậy.

---

### 2. Phát Hiện Co Giật (Seizure Detection)

- **Nguyên lý hoạt động**:
  - Co giật do đột quỵ hoặc động kinh đặc trưng bởi sự rung lắc cơ bắp biên độ nhỏ nhưng lặp lại liên tục với tần số cao.
  - Hệ thống theo dõi tọa độ của **7 vị trí cơ thể quan trọng**: cổ tay trái/phải (`wrists`), mắt cá chân trái/phải (`ankles`), đầu gối trái/phải (`knees`) và đỉnh đầu (`nose`).
  - Dữ liệu được trích xuất trong cửa sổ trượt thời gian thực dài `SEIZURE_WINDOW_SECONDS` (3 giây).
  - **Thuật toán đếm số lần đảo chiều (Oscillation Counting)**: Phân tích đạo hàm vị trí theo thời gian để đếm số lần đổi hướng chuyển động (vận tốc đổi dấu từ âm sang dương hoặc ngược lại). Các rung động nhỏ dưới mức nhiễu ($< 0.005$) sẽ bị loại bỏ.
  - **Tương quan đa bộ phận**: Sự kiện co giật chỉ được xác nhận khi có từ $\ge 2$ bộ phận cơ thể cùng dao động vượt ngưỡng `SEIZURE_OSCILLATION_THRESHOLD` (8 lần) với biên độ vượt `SEIZURE_MIN_AMPLITUDE` (0.015).
- **Tham số cốt lõi**:
  - `SEIZURE_WINDOW_SECONDS = 3.0`: Cửa sổ trượt thời gian phân tích (giây).
  - `SEIZURE_OSCILLATION_THRESHOLD = 8`: Số lần đảo chiều tối thiểu trong cửa sổ.
  - `SEIZURE_MIN_AMPLITUDE = 0.015`: Biên độ dao động tối thiểu để loại bỏ rung tay tự nhiên.
  - `SEIZURE_MIN_BODY_PARTS = 2`: Số lượng bộ phận cơ thể dao động đồng thời.

---

### 3. Phát Hiện Bất Động (Immobility Detection)

- **Nguyên lý hoạt động**:
  - Sau khi bị đột quỵ hoặc chấn thương ngã, bệnh nhân thường mất ý thức hoặc bị liệt nửa người dẫn đến trạng thái nằm bất động trên sàn nhà.
  - Thuật toán kích hoạt khi thân người nằm ở nửa dưới khung hình gần mặt sàn (`torso_y > IMMOBILITY_FLOOR_Y_THRESHOLD = 0.65`).
  - Tính tổng khoảng cách di chuyển Euclidean tích lũy của toàn bộ 13 điểm mốc cơ thể chính giữa hai khung hình liên tiếp:
    $$D_{\text{total}} = \sum_{i=1}^{13} \sqrt{(x_{i, t} - x_{i, t-1})^2 + (y_{i, t} - y_{i, t-1})^2}$$
  - Nếu $D_{\text{total}} < \text{IMMOBILITY\_MOVEMENT\_THRESHOLD}$ (0.008), bộ đếm thời gian bất động bắt đầu tính.
  - **Cơ chế leo thang độ nghiêm trọng (Severity Escalation)**:
    - Bất động $\ge 30\text{s}$: Kích hoạt cảnh báo mức `LOW`.
    - Bất động $\ge 60\text{s}$: Nâng cấp lên `MEDIUM`.
    - Bất động $\ge 120\text{s}$: Nâng cấp lên `HIGH`.
    - Bất động $\ge 180\text{s}$: Nâng cấp lên `CRITICAL`.
- **Tham số cốt lõi**:
  - `IMMOBILITY_TIMEOUT = 30.0`: Thời gian bất động tối thiểu (giây) bắt đầu kích hoạt cảnh báo.
  - `IMMOBILITY_MOVEMENT_THRESHOLD = 0.008`: Ngưỡng độ dịch chuyển cơ thể.
  - `IMMOBILITY_FLOOR_Y_THRESHOLD = 0.65`: Ngưỡng nhận diện vị trí nằm sàn ($y = 0$ đỉnh, $y = 1$ đáy).

---

## 🛡️ Giảm Thiểu Cảnh Báo Sai (False Positive Reduction)

Báo động sai (False Positive) là vấn đề lớn nhất của các hệ thống an toàn thị giác máy tính. Dự án áp dụng phối hợp **7 giải pháp thông minh** để giảm tối đa báo động giả:

1. **Nhận diện giường & đồ nội thất (Bed/Furniture Detection)**:
   - Module `EnvironmentAnalyzer` sử dụng thuật toán phát hiện biên cạnh Canny kết hợp lọc contour diện tích lớn ở nửa dưới khung hình để tự động nhận dạng vị trí giường hoặc nệm ngủ.
   - Khi người nằm trên giường, các cảnh báo ngã hoặc bất động sẽ tự động bị chặn (`suppressed=True`) với lý do *"Người đang nằm trên giường ngủ"*.
2. **Vùng an toàn tùy biến (Safe Zones)**:
   - Cho phép người dùng trực tiếp dùng chuột khoanh vùng các khu vực an toàn (sofa, thảm tập yoga, giường cá nhân) trên giao diện quan sát.
   - Khi tọa độ trọng tâm người rơi vào vùng này, hệ thống tự động gắn cờ bỏ qua cảnh báo nguy hiểm.
3. **Phân tích chuyển động từ từ (Gradual Movement Analysis)**:
   - Phân biệt giữa hành vi chủ động cúi xuống, ngồi bệt xuống sàn hoặc tập thể dục (tốc độ hạ thấp diễn ra đều và chậm) với cú ngã đột quỵ (vận tốc gia tăng đột ngột theo phương thẳng đứng).
4. **Nhận biết chu kỳ ngày/đêm (Time-of-day Awareness)**:
   - Tự động nhận diện khung giờ ban đêm (`22:00` đến `06:00`). Trong thời gian này, người cao tuổi thường ngủ say và bất động trong thời gian dài.
   - Hệ thống tự động giảm độ nhạy cảnh báo xuống 30% (`NIGHTTIME_SENSITIVITY_REDUCTION = 0.3`) để tránh đánh thức người thân giữa đêm.
5. **Xác nhận đa tín hiệu (Multi-Signal Confirmation)**:
   - Nếu xảy ra hiện tượng kết hợp (vừa ngã vừa co giật, hoặc ngã xong bất động), độ tin cậy của sự kiện sẽ được cộng thưởng thêm điểm (`MULTI_SIGNAL_BOOST = +0.15`), giúp ưu tiên xử lý tức thời các tình huống nguy cấp thực sự.
6. **Thời gian chờ giữa các cảnh báo (Alert Cooldown)**:
   - Đặt ngưỡng giãn cách 60 giây (`ALERT_COOLDOWN = 60`) giữa hai lần gửi cảnh báo liên tiếp, tránh tình trạng spam liên tục hàng chục thông báo làm nghẽn kênh liên lạc khi sự cố đang diễn ra.
7. **Ngưỡng tin cậy động (Confidence Thresholds)**:
   - Đặt ngưỡng sàn độ tin cậy `CONFIDENCE_THRESHOLD = 0.55`. Các biến cố xuất phát từ nhiễu camera, bóng mờ hoặc mốc MediaPipe chập chờn sẽ bị loại bỏ ngay từ đầu.

---

## 🚀 Cài Đặt & Sử Dụng

### Yêu Cầu Hệ Thống
- **Hệ điều hành**: Windows 10/11, Linux (Ubuntu 20.04+), macOS.
- **Python**: Phiên bản **Python 3.8+** (khuyên dùng Python 3.10 hoặc 3.11).
- **Phần cứng**:
  - CPU: Tối thiểu 4 nhân (Intel Core i3/i5 thế hệ 8+ hoặc AMD Ryzen 3/5+).
  - RAM: Tối thiểu 4GB.
  - Camera: Webcam tích hợp / cổng USB độ phân giải tối thiểu 720p hoặc IP Camera hỗ trợ luồng RTSP.

---

### Cài Đặt

1. **Clone repository về máy**:
   ```bash
   git clone https://github.com/your-username/stroke-detection-system.git
   cd stroke-detection-system
   ```

2. **Tạo và kích hoạt môi trường ảo (khuyên dùng)**:
   - *Trên Windows (PowerShell)*:
     ```powershell
     python -m venv venv
     .\venv\Scripts\Activate.ps1
     ```
   - *Trên Linux / macOS*:
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```

3. **Cài đặt các gói thư viện phụ thuộc**:
   ```bash
   pip install -r requirements.txt
   ```

---

### Cấu Hình Telegram Bot

Để nhận thông báo khẩn cấp kèm hình ảnh snapshot trực tiếp qua Telegram:

1. **Tạo Bot mới**:
   - Mở ứng dụng Telegram, tìm kiếm tài khoản `@BotFather`.
   - Gửi lệnh `/newbot`, sau đó nhập tên đại diện và username của bot theo hướng dẫn.
   - Nhận mã **Bot Token** (ví dụ: `7123456789:AAFlm3k_0AbCdEfGhIjKlMnOpQrStUvWxYz`).
2. **Lấy Chat ID**:
   - Tìm kiếm bot `@userinfobot` hoặc `@getmyid_bot` trên Telegram và nhấn **Start**.
   - Bot sẽ trả về **Id** của bạn (ví dụ: `987654321`).
   - Mở cuộc trò chuyện với bot bạn vừa tạo ở bước 1 và bấm **Start** (bắt buộc để bot có quyền gửi tin nhắn cho bạn).
3. **Thiết lập biến môi trường**:
   - *Trên Windows (PowerShell)*:
     ```powershell
     $env:STROKE_TELEGRAM_TOKEN="7123456789:AAFlm3k_0AbCdEfGhIjKlMnOpQrStUvWxYz"
     $env:STROKE_TELEGRAM_CHAT_IDS="987654321"
     ```
   - *Trên Linux / macOS*:
     ```bash
     export STROKE_TELEGRAM_TOKEN="7123456789:AAFlm3k_0AbCdEfGhIjKlMnOpQrStUvWxYz"
     export STROKE_TELEGRAM_CHAT_IDS="987654321"
     ```
   *(Ngoài ra, bạn cũng có thể gán trực tiếp chuỗi Token và Chat ID vào file [config.py](file:///C:/Users/Admin/.gemini/antigravity/scratch/stroke-detection-system/config.py)).*

---

### Chạy Chương Trình

Hệ thống hỗ trợ nhiều chế độ chạy linh hoạt thông qua tham số dòng lệnh:

```bash
# 1. Chạy với Webcam mặc định (Camera index 0)
python main.py

# 2. Chạy với Camera IP qua đường dẫn RTSP
python main.py --source "rtsp://admin:password@192.168.1.100:554/stream"

# 3. Kích hoạt Web Dashboard (Truy cập tại http://localhost:5000)
python main.py --dashboard

# 4. Chạy chế độ ngầm không hiển thị cửa sổ OpenCV (Headless server / Raspberry Pi)
python main.py --no-display --dashboard

# 5. Tải trước file cấu hình vùng an toàn JSON
python main.py --safe-zones safe_zones.json
```

---

## ⌨️ Phím Tắt

Khi cửa sổ hiển thị video OpenCV đang hoạt động, bạn có thể tương tác nhanh bằng các phím tắt sau:

| Phím | Chức Năng | Chi Tiết |
|:---:|:---|:---|
| <kbd>q</kbd> | **Thoát chương trình** | Ngắt kết nối camera, giải phóng tài nguyên và đóng toàn bộ cửa sổ an toàn. |
| <kbd>s</kbd> | **Chụp ảnh hiện trường** | Lưu ngay khung hình hiện tại thành file ảnh `snapshot_<timestamp>.jpg` để đối chiếu. |
| <kbd>r</kbd> | **Reset Detectors** | Đặt lại trạng thái ban đầu của máy dò (xóa lịch sử rơi ngã, bộ đếm bất động và danh sách sự kiện đang hoạt động). |
| <kbd>z</kbd> | **Lưu vùng an toàn (Safe Zone)** | Sau khi nhấn và kéo chuột trên màn hình để tạo khung hình chữ nhật, nhấn `z` để lưu vùng này vào danh sách vùng an toàn. |

---

## 📁 Cấu Trúc Dự Án

Chi tiết sơ đồ cấu trúc thư mục của dự án:

```text
stroke-detection-system/
├── config.py                 # Cấu hình trung tâm: các tham số phát hiện, ngưỡng, API token, email
├── models.py                 # Định nghĩa các Data Model (PoseData, DetectionEvent, AlertInfo, SystemStatus)
├── camera_manager.py         # Quản lý luồng video (Webcam/IP Camera RTSP), hỗ trợ tự động kết nối lại
├── pose_estimator.py         # Trích xuất mốc cơ thể (landmarks) thời gian thực bằng MediaPipe Pose
├── fall_detector.py          # Bộ phát hiện ngã (vận tốc rơi dọc, góc thân người, máy trạng thái FSM)
├── seizure_detector.py       # Bộ phát hiện co giật (phân tích tần số dao động đa bộ phận cơ thể)
├── immobility_detector.py    # Bộ phát hiện bất động (theo dõi vi chuyển động trên sàn nhà và leo thang cảnh báo)
├── environment_analyzer.py   # Phân tích bối cảnh không gian sống (phát hiện giường ngủ, nệm, sofa, safe zones)
├── stroke_risk_engine.py     # Bộ điều phối trung tâm: tổng hợp sự kiện, multi-signal boost, HUD overlay
├── alert_manager.py          # Điều phối thông báo đa kênh bất đồng bộ (Telegram Bot, Email SMTP, Sound beep)
├── dashboard.py              # Web server Flask cung cấp RESTful API và luồng MJPEG Video Stream
├── main.py                   # File thực thi chính (CLI parser, mouse callback tạo safe zone, event loop)
├── requirements.txt          # Danh sách thư viện Python phụ thuộc của dự án
├── README.md                 # Tài liệu hướng dẫn toàn diện dự án (Tiếng Việt)
└── templates/
    └── index.html            # Giao diện Web Dashboard thời gian thực hiện đại (Dark Theme)
```

---

## ⚙️ Tùy Chỉnh

Mọi tham số hoạt động của hệ thống được tập trung trong file [config.py](file:///C:/Users/Admin/.gemini/antigravity/scratch/stroke-detection-system/config.py). Bạn có thể dễ dàng điều chỉnh độ nhạy để phù hợp với môi trường phòng thực tế:

| Tham Số | Giá Trị Mặc Định | Mô Tả & Hướng Dẫn Tinh Chỉnh |
|:---|:---:|:---|
| `FALL_VELOCITY_THRESHOLD` | `0.12` | Vận tốc rơi dọc tối thiểu để nhận diện ngã. Giảm nếu muốn nhạy hơn; tăng nếu hay bị báo nhầm khi ngồi nhanh. |
| `FALL_ANGLE_THRESHOLD` | `45.0` | Góc thân người so với phương ngang (độ). Nếu thân người nghiêng $< 45^\circ$, hệ thống nghi vấn ngã. |
| `FALL_RECOVERY_TIMEOUT` | `3.0` | Số giây chờ nạn nhân tự đứng dậy trước khi gửi cảnh báo ngã chính thức. |
| `SEIZURE_OSCILLATION_THRESHOLD` | `8` | Số lần đổi chiều dao động tối thiểu trong 3 giây để xác nhận co giật. |
| `SEIZURE_WINDOW_SECONDS` | `3.0` | Độ dài cửa sổ thời gian (giây) dùng để phân tích tần số dao động. |
| `SEIZURE_MIN_AMPLITUDE` | `0.015` | Biên độ dao động tối thiểu (chuẩn hóa). Giúp bỏ qua các cử động run tay nhẹ. |
| `SEIZURE_MIN_BODY_PARTS` | `2` | Số bộ phận cơ thể cần dao động đồng thời để kích hoạt cảnh báo co giật. |
| `IMMOBILITY_TIMEOUT` | `30.0` | Số giây nằm bất động trên sàn trước khi phát cảnh báo cấp độ đầu tiên. |
| `IMMOBILITY_MOVEMENT_THRESHOLD` | `0.008` | Ngưỡng vi chuyển động. Nếu tổng độ lệch $< 0.008$, người được coi là bất động. |
| `IMMOBILITY_FLOOR_Y_THRESHOLD` | `0.65` | Ngưỡng tọa độ Y xác định người đang ở sát sàn nhà ($0.0$: đỉnh, $1.0$: đáy sàn). |
| `CONFIDENCE_THRESHOLD` | `0.55` | Ngưỡng tin cậy tối thiểu của sự kiện để kích hoạt hệ thống cảnh báo. |
| `ALERT_COOLDOWN` | `60` | Thời gian giãn cách tối thiểu (giây) giữa các lần gửi cảnh báo để chống spam. |
| `PROCESS_EVERY_N_FRAMES` | `2` | Xử lý mỗi N khung hình để tiết kiệm tài nguyên CPU/GPU (bỏ qua bớt frame). |
| `TIME_OF_DAY_AWARENESS` | `True` | Bật/Tắt tính năng tự điều chỉnh độ nhạy theo ban đêm (`22:00` - `06:00`). |
| `NIGHTTIME_SENSITIVITY_REDUCTION` | `0.3` | Tỷ lệ giảm độ nhạy vào ban đêm (giảm 30% để tránh báo sai khi ngủ). |

---

## 📊 Web Dashboard

Hệ thống tích hợp sẵn một Web Dashboard hiện đại phục vụ việc giám sát từ xa mà không cần ngồi trực tiếp tại máy tính gắn camera:

- **Địa chỉ truy cập**: Mở trình duyệt và truy cập `http://localhost:5000` (hoặc `http://<IP_MAY_TRAM>:5000` trong mạng LAN).
- **Các tính năng nổi bật trên Dashboard**:
  1. **Luồng Video Trực Tiếp (Live Video Feed)**: Truyền tải luồng MJPEG thời gian thực với độ trễ cực thấp, hiển thị khung xương chuyển động và thanh HUD chỉ số rủi ro.
  2. **Huy hiệu Rủi Ro Động (Risk Badge)**: Thay đổi màu sắc trực quan theo cấp độ rủi ro:
     - 🟢 **Bình thường (NORMAL)**: Hệ thống an toàn, người sinh hoạt bình thường.
     - 🟡 **Thấp (LOW)**: Phát hiện dấu hiệu bất thường nhẹ.
     - 🟠 **Trung bình (MEDIUM)**: Bất động quá 60s hoặc dấu hiệu co giật sơ bộ.
     - 🔴 **Cao (HIGH)**: Ngã đã xác nhận hoặc bất động quá 120s.
     - 🚨 **Nghiêm trọng (CRITICAL)**: Ngã kết hợp bất động/co giật, hiệu ứng nhấp nháy đỏ báo động khẩn cấp.
  3. **Thẻ Thống Kê Tổng Quan**: Cập nhật tức thời trạng thái kết nối camera, nhận diện người, tốc độ khung hình (FPS), thời gian chạy liên tục (Uptime) và tổng số lần cảnh báo đã gửi.
  4. **Bảng Nhật Ký Sự Kiện (Recent Event History)**: Tự động cập nhật mỗi 2 giây qua AJAX, ghi nhận mốc thời gian chi tiết, loại sự kiện, mức độ nghiêm trọng, độ tin cậy (%) và mô tả cụ thể.

---

## ⚠️ Giới Hạn

1. **Tính chất học thuật**: Đây là dự án nghiên cứu của sinh viên, **không phải là thiết bị y tế tiêu chuẩn** và không có giá trị pháp lý trong điều trị, cấp cứu y khoa.
2. **Yêu cầu về điều kiện chiếu sáng**: Giải thuật nhận diện mốc cơ thể của MediaPipe phụ thuộc vào ánh sáng môi trường. Trong điều kiện phòng quá tối hoặc bị ngược sáng mạnh, độ chính xác nhận diện sẽ bị suy giảm đáng kể.
3. **Theo dõi đơn người (Single-person)**: Kiến trúc hiện tại tối ưu tốt nhất cho môi trường phòng đơn (1 người trong khung hình). Khi có nhiều người di chuyển cùng lúc, MediaPipe có thể bị nhầm lẫn giữa các mốc cơ thể của những người khác nhau.
4. **Góc đặt Camera**: Để hệ thống đạt độ chính xác cao nhất, camera nên được lắp đặt ở vị trí cao từ $2.0\text{m} - 2.5\text{m}$, hướng góc nhìn chéo xuống bao quát toàn bộ diện tích sàn nhà và khu vực sinh hoạt.

---

## 🔮 Hướng Phát Triển

Trong tương lai, dự án có thể được nâng cấp và mở rộng theo các hướng nghiên cứu sau:

- [ ] **Tích hợp mô hình Deep Learning nhận diện hành vi không gian - thời gian**: Ứng dụng ST-GCN (Spatial-Temporal Graph Convolutional Networks) hoặc Video Swin Transformer để nhận biết các cử động ngã phức tạp với độ chính xác cao hơn.
- [ ] **Hỗ trợ giám sát đa Camera (Multi-camera tracking)**: Hợp nhất dữ liệu từ nhiều camera để giám sát toàn bộ căn nhà, tự động chuyển luồng khi người di chuyển giữa các phòng.
- [ ] **Nhận diện dấu hiệu méo mặt theo chuẩn FAST (Face Asymmetry)**: Tích hợp MediaPipe Face Mesh để phát hiện sớm dấu hiệu xệ cơ mặt, méo miệng – một trong những triệu chứng lâm sàng quan trọng nhất của đột quỵ não.
- [ ] **Phân tích âm thanh và tiếng kêu cứu (Audio/Speech Analysis)**: Kết hợp microphone để nhận diện tiếng kêu cứu (*"Cứu tôi với"*, *"Help"*) hoặc âm thanh va đập mạnh khi ngã.
- [ ] **Tích hợp hệ sinh thái y tế thông minh**: Kết nối API với hệ thống quản lý bệnh viện hoặc gọi điện tự động thông báo đến tổng đài cấp cứu 115.
- [ ] **Phát triển ứng dụng di động**: Viết ứng dụng di động bằng Flutter / React Native để nhận Push Notification kèm video clip hiện trường tức thời.

---

## 📄 Giấy Phép

Dự án được phân phối dưới giấy phép **MIT License**. Bạn được tự do sử dụng, chỉnh sửa và phát triển tiếp cho các mục đích học tập và nghiên cứu phi thương mại.
