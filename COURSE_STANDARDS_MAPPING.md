# Bảng Đối Chiếu Toàn Diện Tiêu Chuẩn Học Phần Nhập Môn Kỹ Thuật (ET-E9 HUST) — HealthGuard AI

Tài liệu này ánh xạ chi tiết toàn bộ **14 tài liệu chuẩn, biểu mẫu, rubrics và bài mẫu tham khảo** trong thư mục Google Drive của học phần *Nhập môn Kỹ thuật Điện tử – Viễn thông* (`1s8VoH0Re_0LI6fSSxzO2v2m1qi61_B2Q`) sang các mô-đun phần mềm, kịch bản thực nghiệm và bộ hồ sơ bảo vệ của dự án **HealthGuard AI — Hệ thống phát hiện sớm nguy cơ đột quỵ qua camera**.

---

## 1. Bảng Ánh Xạ 1-1 Giữa Tài Liệu Môn Học Và Sản Phẩm HealthGuard AI

| STT | Tài liệu chuẩn trên Google Drive | Yêu cầu cốt lõi của học phần | Thành phần đáp ứng trong dự án HealthGuard AI (`d:\ASD`) | Trạng thái |
| :---: | :--- | :--- | :--- | :---: |
| 1 | `1.jpg`, `2.jpg`, `3.jpg`, `4.jpg` | Thang điểm chấm đồ án (Rubric), quy trình thiết kế kỹ thuật từ khảo sát $\rightarrow$ phân tích chức năng $\rightarrow$ lựa chọn phương án $\rightarrow$ thiết kế $\rightarrow$ thử nghiệm $\rightarrow$ kết luận. | Toàn bộ cấu trúc 7 Phần của `bao_cao_san_pham.tex` / `report/bao_cao_san_pham.pdf` và 8 Phần của slide `report/HealthGuard_AI_Defense.pptx` bám sát 100% thang điểm. | Hoàn thành |
| 2 | `Mau bao cao BTL.docx` | Mẫu báo cáo chuẩn Trường Điện – Điện tử (ĐHBK Hà Nội): khung viền trang bìa, Lời cảm ơn, Tóm tắt 4 ý, Mục lục dot-leaders, đánh số `- 1 -`, bảng/hình đánh số theo Phần (`1.1`, `2.1`, `3.1`...) với chú thích in nghiêng bên dưới. | Hiện thực hóa chính xác trong `bao_cao_san_pham.tex` và biên dịch ra `report/bao_cao_san_pham.pdf` (31 trang, 20 bảng, 11 hình) kèm gói `report/Overleaf_Report_HealthGuard.zip`. | Hoàn thành |
| 3 | `Bảng kiểm tra test thử.xlsx` | Biểu mẫu kiểm thử định lượng nhiều lần đo liên tiếp (5 trường hợp $\times$ 5 lần thử = 25 phép đo), có cột đầu ra hệ thống đối chiếu với **Ground Truth (Kết quả thực tế)** và **Baseline**. | Script tự động tái lập `scripts/run_experiments.py` xuất trực tiếp ra `report/Bang_kiem_tra_test_thu_HealthGuard.xlsx` và `report/experiment_results.csv` (đạt 25/25 phép đo chính xác). | Hoàn thành |
| 4 | `Nhúng nhi đồng 1.pptx` | Slide bảo vệ mẫu: chia rõ 8 phần La Mã (`I. Giới thiệu ý tưởng` $\rightarrow$ `VIII. Kết luận`), nhiều bảng thông số đối chiếu, hình vẽ sơ đồ khối phân biệt đường nguồn/dữ liệu, nhúng ảnh thực nghiệm và video demo sản phẩm. | Tệp trình chiếu `report/HealthGuard_AI_Defense.pptx` (28 slides, 10 bảng kỹ thuật, 5 hình ảnh thực tế và nhúng trực tiếp video `report/demo_end_to_end.mp4`). | Hoàn thành |
| 5 | `Bài tập tuần 5_Tinkercad.docx` | Tư duy mô phỏng, thiết kế sơ đồ kết nối phần cứng – phần mềm, quy định rõ cổng giao tiếp và bảng tham số ngưỡng trước khi triển khai thực tế. | Phần 4 của báo cáo (`Hình 4.1` — Sơ đồ kết nối tổng thể có chú giải Đường cấp nguồn / Đường dữ liệu; `Bảng 4.1` — Khai báo cổng `:5000`, `:8554`, `:587` và các ngưỡng trong `config.py`). | Hoàn thành |
| 6 | `Báo cáo cuối kì_Nhúng-Nhi-Đồng.docx` & `.pdf` | Bài mẫu tham khảo số 1 (`Nhúng-Nhi-Đồng`): văn phong kỹ thuật tự nhiên, trực quan, không hàn lâm sáo rỗng; trình bày rõ khảo sát người dùng, bảng so sánh thị trường, hàm mục tiêu trọng số và code mẫu. | Áp dụng xuyên suốt trong `bao_cao_san_pham.tex`: biểu đồ khảo sát 50 hộ gia đình (`Hình 1.1`, `Hình 1.2`), 3 bảng khảo sát thị trường (`Bảng 1.2`–`1.4`), 6 bảng chấm điểm trọng số và hộp code mẫu macOS. | Hoàn thành |
| 7 | `Báo cáo nhập môn kĩ thuật_SmartHome.pdf` & `.docx` | Bài mẫu tham khảo số 2 (`SmartHome`): trình bày rõ bảng tín hiệu Vào/Ra, cây phân rã chức năng, sơ đồ khối phân biệt màu sắc đường nguồn và đường dữ liệu, lưu đồ thuật toán chi tiết. | Đáp ứng tại `Bảng 2.1` (7 tín hiệu I/O), `Hình 2.1` (cây phân rã 3 nhánh), `Hình 3.1` & `Hình 4.1` (tách biệt đường nguồn đỏ nét đứt và đường dữ liệu xanh nét liền kèm Legend), `Hình 4.2` & `4.3` (lưu đồ FSM). | Hoàn thành |

---

## 2. Đối Chiếu Các Chuẩn Phương Pháp Luận Kỹ Thuật Bắt Buộc

### 2.1. Phân tích vấn đề theo mô hình 4W+1H
- **Where (Ở đâu):** Phòng khách, hành lang, phòng ngủ người cao tuổi, viện dưỡng lão quy mô vừa và nhỏ (Mục `1.1.1`).
- **Who (Ai sử dụng):** 4 nhóm đối tượng cụ thể trong `Bảng 1.1` (người cao tuổi sống một mình, bệnh nhân tiền sử tim mạch/huyết áp, con cái đi làm xa, điều dưỡng trực).
- **When (Khi nào):** Giám sát liên tục 24/7 ban ngày, ban đêm/rạng sáng và chế độ `Demo Mode` khi bảo vệ đồ án (Mục `1.1.3`).
- **Why (Tại sao cần thiết):** Khảo sát thực tế 50 gia đình tại Hà Nội (`Hình 1.1`: 62% chưa có giải pháp, 84% sẵn sàng dùng Camera AI không tiếp xúc thay vì đeo vòng tay hay quên sạc).
- **How / What (Chức năng mong muốn):** Khảo sát ngân sách và 6 nhóm chức năng cốt lõi (`Hình 1.2a`, `Hình 1.2b`).

### 2.2. Hàm truyền đạt của hệ thống (`Hàm truyền đạt` `O = f(I)`)
- Được định nghĩa tường minh tại Mục `2.1.3` của báo cáo và Phần `II` của slide bảo vệ:
  $$O = f(I), \quad I = \{F_t, Z_{\text{safe}}, G_{\text{cancel}}, \Theta_{\text{cfg}}\}, \quad O = \{R_t, A_{\text{alert}}, V_{\text{mp4}}, H_{\text{hud}}\}$$
- Ánh xạ $f = f_{\text{decision}} \circ f_{\text{FSM}} \circ f_{\text{pose}}$ kết hợp chuẩn hóa chiều dài cơ thể $L$, máy trạng thái té ngã 4 bước, bộ đếm bất động neo tọa độ 4 bậc và bộ lọc vùng an toàn `Safe Zone`.

### 2.3. Lập kế hoạch theo tiêu chuẩn `SMART`
- `Bảng 2.3` (`\label{tab:plan}`) lập kế hoạch 11 tuần học kỳ với đầy đủ cột **Ngày bắt đầu** (`01/09/2026` $\rightarrow$ `10/11/2026`), **Kế hoạch kết thúc** (`07/09/2026` $\rightarrow$ `16/11/2026`), người phụ trách cụ thể (`Lê Minh Hoàng`, `Phạm Quốc Đạt`, `Cả nhóm`) và đầu ra định lượng rõ ràng.

### 2.4. Lựa chọn phương án kỹ thuật bằng hàm mục tiêu trọng số (`u = \sum w_i x_i`)
- Áp dụng công thức hàm mục tiêu tuyến tính `u = \sum w_i \cdot x_i` với $\sum w_i = 1,00$ cho toàn bộ 6 quyết định kỹ thuật trọng yếu trong Phần 3:
  1. **Mô hình Pose Estimation (`Bảng 3.2`):** $u = 0,35x_1 + 0,30x_2 + 0,20x_3 + 0,15x_4$ $\rightarrow$ Chọn **MediaPipe Pose Full** ($u = 8,85$).
  2. **Mô hình nhận diện nội thất (`Bảng 3.4`):** $u = 0,35x_1 + 0,35x_2 + 0,30x_3$ $\rightarrow$ Chọn **EfficientDet-Lite0** ($u = 9,14$).
  3. **Thiết bị Camera đầu vào (`Bảng 3.6`):** $u = 0,35x_1 + 0,30x_2 + 0,20x_3 + 0,15x_4$ $\rightarrow$ Chọn **Camera IP RTSP + Fallback Webcam đa nguồn** ($u = 8,24$).
  4. **Kênh gửi cảnh báo (`Bảng 3.8`):** $u = 0,35x_1 + 0,25x_2 + 0,25x_3 + 0,15x_4$ $\rightarrow$ Chọn **Ntfy.sh Push + Email Gmail SMTP** ($u = 9,46$).
  5. **Cơ sở dữ liệu nhật ký (`Bảng 3.10`):** $u = 0,40x_1 + 0,30x_2 + 0,30x_3$ $\rightarrow$ Chọn **SQLite3 nhúng** ($u = 9,26$).
  6. **Nền tảng Giao diện (`Bảng 3.12`):** $u = 0,40x_1 + 0,35x_2 + 0,25x_3$ $\rightarrow$ Chọn **Flask Web Dashboard + Desktop WebView/CustomTkinter** ($u = 9,39$).
