"""Generate HealthGuard_AI_Defense.pptx in d:\\ASD\\report\\ using the HUST Drive PPTX template backgrounds."""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

ROOT = Path(r"d:\ASD\report")
IMG_DIR = ROOT / "slides" / "images"
OUT_PPTX = ROOT / "HealthGuard_AI_Defense.pptx"

CRIMSON = RGBColor(0xC0, 0x00, 0x00)
DARK_RED = RGBColor(0xC0, 0x20, 0x34)
AMBER = RGBColor(0xE5, 0x9C, 0x0A)
DARK_TEXT = RGBColor(0x1E, 0x22, 0x29)
MUTED = RGBColor(0x52, 0x58, 0x66)
SOFT_GRAY = RGBColor(0xF7, 0xF7, 0xF9)
LIGHT_RED = RGBColor(0xFD, 0xF2, 0xF2)
BLUE = RGBColor(0x00, 0x66, 0xCC)
BLUE_BG = RGBColor(0xEF, 0xF6, 0xFF)
TEAL = RGBColor(0x00, 0x80, 0x80)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xD8, 0xDC, 0xE3)

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def add_bg(slide, name: str):
    path = IMG_DIR / name
    if path.exists():
        slide.shapes.add_picture(str(path), Inches(0), Inches(0), width=prs.slide_width, height=prs.slide_height)


def add_header(slide, title: str, page_num: int):
    add_bg(slide, "bg_content.png")
    tb = slide.shapes.add_textbox(Inches(0.42), Inches(0.08), Inches(12.2), Inches(0.62))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.name = "Arial"
    p.font.size = Pt(20)
    p.font.bold = True
    p.font.color.rgb = WHITE

    pb = slide.shapes.add_textbox(Inches(12.2), Inches(7.08), Inches(0.9), Inches(0.32))
    pf = pb.text_frame
    pp = pf.paragraphs[0]
    pp.alignment = PP_ALIGN.RIGHT
    pp.text = f"- {page_num} -"
    pp.font.name = "Arial"
    pp.font.size = Pt(11)
    pp.font.bold = True
    pp.font.color.rgb = CRIMSON


def add_card(slide, left, top, width, height, title: str, bullets: list[str], header_color=DARK_RED, bg_color=SOFT_GRAY):
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    card.fill.solid()
    card.fill.fore_color.rgb = bg_color
    card.line.color.rgb = header_color
    card.line.width = Pt(1.0)

    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(0.42))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = header_color
    hdr.line.fill.background()
    htf = hdr.text_frame
    htf.vertical_anchor = MSO_ANCHOR.MIDDLE
    hp = htf.paragraphs[0]
    hp.text = f"  {title}"
    hp.font.name = "Arial"
    hp.font.size = Pt(13)
    hp.font.bold = True
    hp.font.color.rgb = WHITE

    tb = slide.shapes.add_textbox(Inches(left + 0.14), Inches(top + 0.48), Inches(width - 0.28), Inches(height - 0.56))
    tf = tb.text_frame
    tf.word_wrap = True
    for idx, b in enumerate(bullets):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = f"• {b}"
        p.space_after = Pt(5)
        p.font.name = "Arial"
        p.font.size = Pt(12.5)
        p.font.color.rgb = DARK_TEXT


def add_section_divider(roman: str, title: str, bullets: list[str], page_num: int):
    slide = prs.slides.add_slide(BLANK)
    add_header(slide, f"Phần {roman}: {title}", page_num)

    left_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(1.35), Inches(5.4), Inches(4.8))
    left_card.fill.solid()
    left_card.fill.fore_color.rgb = DARK_RED
    left_card.line.fill.background()
    tf = left_card.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.45)
    tf.margin_top = Inches(0.65)
    p1 = tf.paragraphs[0]
    p1.text = roman
    p1.font.name = "Arial"
    p1.font.size = Pt(48)
    p1.font.bold = True
    p1.font.color.rgb = WHITE
    p2 = tf.add_paragraph()
    p2.text = title
    p2.space_before = Pt(18)
    p2.font.name = "Arial"
    p2.font.size = Pt(24)
    p2.font.bold = True
    p2.font.color.rgb = WHITE

    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1.1), Inches(2.85), Inches(2.2), Inches(0.06))
    bar.fill.solid()
    bar.fill.fore_color.rgb = AMBER
    bar.line.fill.background()

    add_card(slide, 6.35, 1.35, 6.35, 4.8, "Nội dung trọng tâm", bullets)


def add_table(slide, left, top, width, height, headers: list[str], rows: list[list[str]], col_widths=None, highlight_last=False, highlight_row=None):
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(left), Inches(top), Inches(width), Inches(height))
    table = shape.table
    if col_widths:
        for i, w in enumerate(col_widths):
            table.columns[i].width = Inches(w)

    for c_idx, h in enumerate(headers):
        cell = table.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = DARK_RED
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.text = h
        p.font.name = "Arial"
        p.font.size = Pt(11)
        p.font.bold = True
        p.font.color.rgb = WHITE

    for r_idx, row in enumerate(rows):
        is_hl = (highlight_last and r_idx == len(rows) - 1) or (highlight_row is not None and r_idx == highlight_row)
        bg = LIGHT_RED if is_hl else (SOFT_GRAY if r_idx % 2 == 1 else WHITE)
        for c_idx, val in enumerate(row):
            cell = table.cell(r_idx + 1, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = val
            p.font.name = "Arial"
            p.font.size = Pt(10.5)
            p.font.bold = is_hl
            p.font.color.rgb = DARK_TEXT


# 1. Title Slide
s1 = prs.slides.add_slide(BLANK)
add_bg(s1, "bg_title.png")
logo_path = IMG_DIR / "logo_hust.jpg"
if logo_path.exists():
    s1.shapes.add_picture(str(logo_path), Inches(0.75), Inches(0.45), height=Inches(0.95))
tb = s1.shapes.add_textbox(Inches(1.60), Inches(0.52), Inches(10.0), Inches(0.8))
tf = tb.text_frame
p = tf.paragraphs[0]
p.text = "ĐẠI HỌC BÁCH KHOA HÀ NỘI  |  TRƯỜNG ĐIỆN – ĐIỆN TỬ"
p.font.name = "Arial"
p.font.size = Pt(14)
p.font.bold = True
p.font.color.rgb = DARK_TEXT
p2 = tf.add_paragraph()
p2.text = "ĐỒ ÁN MÔN HỌC: NHẬP MÔN KĨ THUẬT ĐIỆN TỬ – VIỄN THÔNG"
p2.font.name = "Arial"
p2.font.size = Pt(13)
p2.font.bold = True
p2.font.color.rgb = CRIMSON

tt = s1.shapes.add_textbox(Inches(0.75), Inches(1.85), Inches(10.2), Inches(1.7))
ttf = tt.text_frame
ttf.word_wrap = True
tp = ttf.paragraphs[0]
tp.text = "HỆ THỐNG PHÁT HIỆN SỚM NGUY CƠ ĐỘT QUỴ QUA CAMERA"
tp.font.name = "Arial"
tp.font.size = Pt(28)
tp.font.bold = True
tp.font.color.rgb = CRIMSON
tp2 = ttf.add_paragraph()
tp2.text = "Stroke Risk Detection System — HealthGuard AI"
tp2.space_before = Pt(8)
tp2.font.name = "Arial"
tp2.font.size = Pt(18)
tp2.font.bold = True
tp2.font.color.rgb = DARK_TEXT

rule = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.75), Inches(3.7), Inches(4.2), Inches(0.06))
rule.fill.solid()
rule.fill.fore_color.rgb = AMBER
rule.line.fill.background()

info = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.75), Inches(3.95), Inches(10.1), Inches(2.65))
info.fill.solid()
info.fill.fore_color.rgb = SOFT_GRAY
info.line.color.rgb = BORDER
itf = info.text_frame
itf.word_wrap = True
itf.margin_left = Inches(0.25)
itf.margin_top = Inches(0.14)
for idx, line in enumerate([
    "Nhóm thực hiện: 404 NOT FOUND (Nhóm 6) — Lớp ET LUH 01 K71 (ET2000Q — Mã lớp: 171521)",
    "• Nguyễn Thanh Tú (202614086)   |   Vũ Minh Khôi (202613589)",
    "• Nguyễn Đức Anh (202619694)   |   Lê Hoàng Việt (202617305)",
    "• Phạm Trọng Đức (202612897)",
    "Giảng viên hướng dẫn: TS. Đào Trung Kiên   |   Hà Nội, 10/2026",
]):
    ip = itf.paragraphs[0] if idx == 0 else itf.add_paragraph()
    ip.text = line
    ip.space_after = Pt(4)
    ip.font.name = "Arial"
    ip.font.size = Pt(13)
    ip.font.bold = idx in (0, 4)
    ip.font.color.rgb = DARK_RED if idx == 0 else DARK_TEXT

# 2. Agenda
s2 = prs.slides.add_slide(BLANK)
add_header(s2, "Nội dung trình bày", 2)
add_card(s2, 0.5, 1.00, 6.0, 3.85, "Phần I – IV: Phân tích & Thiết kế", [
    "I. Giới thiệu ý tưởng: 4W+1H, khảo sát 72 phản hồi, đối thủ thị trường.",
    "II. Phân tích chức năng: Đầu vào/Đầu ra, nguyên lý xử lý 3 bước, cây phân rã.",
    "III. Lập kế hoạch: Kế hoạch SMART 11 tuần (01/09–16/11/2026).",
    "IV. Lựa chọn phương án kỹ thuật: Sơ đồ khối & bảng chấm điểm chọn công nghệ.",
])
add_card(s2, 6.8, 1.00, 6.0, 3.85, "Phần V – VIII: Triển khai & Đánh giá", [
    "V. Thiết kế hệ thống & phần mềm: config.py, quy trình 4 bước, Safe Zone, Privacy.",
    "VI. Thử nghiệm: Hiệu năng FPS/ánh sáng & 50 phép đo định lượng vs Baseline.",
    "VII. Thực nghiệm: 4 ảnh HUD thực tế & video demo end-to-end.",
    "VIII. Kết luận & Hướng phát triển: Tổng kết (~90%) & lộ trình Edge AI.",
])
add_card(s2, 0.5, 5.02, 12.3, 1.32, "Mục tiêu cốt lõi của HealthGuard AI", [
    "Giám sát té ngã & bất động sau đột quỵ không tiếp xúc qua camera sẵn có (0 VNĐ phần cứng thêm), xử lý ≥ 20 FPS, lọc báo giả thông minh và cảnh báo đa kênh.",
], header_color=BLUE, bg_color=BLUE_BG)

# Section I
add_section_divider("I", "Giới thiệu ý tưởng", [
    "Phân tích bài toán cấp cứu đột quỵ & té ngã theo mô hình 4W+1H.",
    "Khảo sát thực tế 72 lượt phản hồi qua Google Forms về nhu cầu và chi phí.",
    "So sánh sản phẩm thương mại và đề xuất giải pháp HealthGuard AI.",
], 3)

s4 = prs.slides.add_slide(BLANK)
add_header(s4, "I.1. Xác định vấn đề theo mô hình 4W+1H", 4)
add_card(s4, 0.5, 1.05, 6.0, 5.7, "Bối cảnh & Đối tượng (Who – Where – When)", [
    "Where: Phòng khách, hành lang, phòng ngủ người cao tuổi, viện dưỡng lão.",
    "Who: Người cao tuổi sống một mình, bệnh nhân tiền sử tim mạch/huyết áp, con cái đi làm xa, điều dưỡng trực ca đêm.",
    "When: Giám sát liên tục 24/7 ban ngày, ban đêm và chế độ Demo Mode.",
])
add_card(s4, 6.8, 1.05, 6.0, 5.7, "Tính cấp thiết (Why – How)", [
    "Why: Thời gian vàng cấp cứu đột quỵ rất ngắn; người già hay quên đeo hoặc quên sạc đồng hồ thông minh.",
    "Khảo sát 72 phản hồi Google Forms: 66,7% chỉ dùng camera thường; 29,2% chưa có giải pháp; 73,6% sẵn sàng dùng Camera AI (79,2% kỳ vọng chi phí <1,5 triệu).",
    "How: Tự động bám khung xương 33 khớp, phân tích té ngã/bất động và gửi cảnh báo tức thời.",
], header_color=AMBER)

s5 = prs.slides.add_slide(BLANK)
add_header(s5, "I.2. So sánh giải pháp hiện có trên thị trường", 5)
add_table(
    s5, 0.5, 1.05, 12.3, 4.6,
    ["Giải pháp / Sản phẩm", "Cảm biến", "Chi phí", "Hạn chế", "So sánh với HealthGuard AI"],
    [
        ["Apple Watch / Vòng SOS", "Đeo tay", "1,2 – 11 triệu", "Dễ quên đeo/sạc", "Không phát hiện nằm bất động âm ỉ"],
        ["Vayyar Care / Radar y tế", "Radar 60GHz", "6 – 15 triệu", "Giá rất cao", "Khó phổ cập hộ gia đình bình dân"],
        ["Camera Motion-Only", "Camera RGB", "0,6 – 1,4 triệu", "Báo giả cao", "Không phân biệt ngồi nhanh và ngã"],
        ["KamiCare (Cloud AI)", "Camera + Cloud", "Thuê bao tháng", "Phụ thuộc Internet", "Độ trễ mạng, lo ngại lộ video"],
        ["HealthGuard AI (Nhóm)", "Webcam / RTSP", "0 VNĐ (tận dụng)", "Cần sáng ≥35% nếu thiếu IR", "Xử lý cục bộ, Safe Zone, Privacy Mode"],
    ],
    col_widths=[2.6, 1.7, 1.8, 2.5, 3.7],
    highlight_last=True,
)

# Section II
add_section_divider("II", "Phân tích chức năng", [
    "Xác định rõ các tín hiệu Đầu vào – Đầu ra và nguyên lý xử lý.",
    "Xây dựng cây phân rã chức năng 3 nhánh cốt lõi.",
    "Xác định chỉ tiêu kỹ thuật mục tiêu (FPS, độ trễ, chi phí).",
], 6)

s7 = prs.slides.add_slide(BLANK)
add_header(s7, "II.1. Tín hiệu Đầu vào / Đầu ra & Nguyên lý xử lý", 7)
add_table(
    s7, 0.5, 1.02, 7.1, 5.25,
    ["Thành phần / Tín hiệu", "Vai trò"],
    [
        ["Khung hình video từ Webcam / Camera IP", "Đầu vào"],
        ["Vùng an toàn giường / sofa (Safe Zone)", "Đầu vào"],
        ["Cử chỉ giơ 2 tay qua đầu hủy cảnh báo", "Đầu vào"],
        ["Các ngưỡng thời gian & góc nghiêng (config.py)", "Đầu vào"],
        ["Mức độ rủi ro (Thấp / Trung bình / Cao / Nguy kịch)", "Đầu ra"],
        ["Thông báo đẩy (Ntfy.sh) & Email kèm ảnh sự cố", "Đầu ra"],
        ["Video bằng chứng MP4, nhật ký SQLite & màn hình HUD", "Đầu ra"],
    ],
    col_widths=[5.5, 1.6],
)
add_card(s7, 7.85, 1.02, 4.95, 2.7, "Nguyên lý xử lý (3 bước)", [
    "1. Thu nhận ảnh camera & xác định 33 khớp cơ thể.",
    "2. Căn tỷ lệ theo chiều cao người để đo chính xác ở mọi khoảng cách.",
    "3. Lọc bỏ nằm ngủ trên giường / tự đứng dậy trước khi báo động.",
], header_color=BLUE, bg_color=BLUE_BG)
add_card(s7, 7.85, 3.88, 4.95, 2.39, "Chỉ tiêu kỹ thuật mục tiêu", [
    "Tốc độ xử lý thời gian thực: ≥ 20 FPS.",
    "Thời gian xác nhận té ngã: 3,0 giây (tránh báo nhầm).",
    "Chi phí phần cứng bổ sung: 0 VNĐ.",
], header_color=AMBER)

# Section III
add_section_divider("III", "Lập kế hoạch SMART", [
    "Kế hoạch 11 tuần (01/09/2026 – 16/11/2026) bám sát tiêu chuẩn SMART.",
    "Phân công cụ thể giữa 5 thành viên nhóm 404 Not Found (Nhóm 6): Thanh Tú, Minh Khôi, Đức Anh, Hoàng Việt, Trọng Đức.",
    "Đầu ra định lượng kiểm chứng được theo từng tuần.",
], 8)

s9 = prs.slides.add_slide(BLANK)
add_header(s9, "III.1. Bảng lập kế hoạch thực hiện theo tuần (11 tuần)", 9)
add_table(
    s9, 0.45, 0.98, 12.4, 5.95,
    ["Tuần", "Thời gian", "Nội dung công việc trọng tâm", "Phụ trách", "Đầu ra định lượng"],
    [
        ["1", "01/09–07/09", "Tìm hiểu đề tài, khảo sát nhu cầu (72 phản hồi)", "Cả nhóm", "Số liệu khảo sát"],
        ["2", "08/09–14/09", "Phân tích chức năng, đầu vào/đầu ra hệ thống", "Nguyễn Thanh Tú", "Bảng chức năng"],
        ["3", "15/09–21/09", "Tìm hiểu & so sánh công nghệ, mô hình AI, camera", "Vũ Minh Khôi", "Bảng chọn công nghệ"],
        ["4", "22/09–28/09", "Tìm hiểu kết nối webcam/camera & đọc video mượt", "Vũ Minh Khôi", "Đọc video ≥25 FPS"],
        ["5", "29/09–05/10", "Tìm hiểu & thử nghiệm nhận diện khung xương người", "Nguyễn Đức Anh", "Bám được 33 khớp"],
        ["6", "06/10–12/10", "Làm phần phát hiện té ngã & lọc ngồi/đứng dậy", "Lê Hoàng Việt", "Nhận diện đúng ngã"],
        ["7", "13/10–19/10", "Làm phần đếm bất động 4 mức & lọc giường/sofa", "Phạm Trọng Đức", "Không báo giả khi ngủ"],
        ["8", "20/10–26/10", "Ghép nối hệ thống, gửi cảnh báo điện thoại & lưu log", "Nguyễn Thanh Tú", "Gửi thông báo sự cố"],
        ["9", "27/10–02/11", "Thiết kế giao diện Web/Desktop & chế độ ẩn nền", "Lê Hoàng Việt", "Giao diện trực quan"],
        ["10–11", "03/11–16/11", "Thử nghiệm 50 lần đo, quay lab, viết báo cáo & slide", "Cả nhóm", "Đạt 50/50, Báo cáo & Slide"],
    ],
    col_widths=[0.85, 1.55, 5.2, 1.9, 2.9],
)

# Section IV
add_section_divider("IV", "Lựa chọn phương án kỹ thuật", [
    "Xây dựng sơ đồ khối tổng quan tách biệt đường nguồn và dữ liệu.",
    "So sánh và chấm điểm theo tiêu chí thực tế (chính xác, tốc độ, chi phí).",
    "Đánh giá khách quan cho 6 quyết định kỹ thuật cốt lõi.",
], 10)

s11 = prs.slides.add_slide(BLANK)
add_header(s11, "IV.1. Bảng chấm điểm lựa chọn 6 công nghệ cốt lõi (Thang 10)", 11)
add_table(
    s11, 0.5, 1.05, 12.3, 5.65,
    ["Hạng mục quyết định", "Phương án được chọn", "Điểm", "Lý do vượt trội so với các phương án khác"],
    [
        ["1. Mô hình nhận diện tư thế", "MediaPipe Pose Full", "8,85", "Đủ 33 khớp 3D ổn định ở 21–33 FPS thuần CPU; bản Lite kém khi nghiêng, Heavy <15 FPS."],
        ["2. Nhận diện giường/sofa", "EfficientDet-Lite0 (TFLite)", "9,14", "Khoanh vùng giường/sofa (Safe Zone) nhanh trên CPU hơn SSD MobileNet (8,15) & YOLOv8s (7,40)."],
        ["3. Camera đầu vào", "Camera IP RTSP + Webcam sẵn có", "8,24", "Tận dụng webcam sẵn có khi thử nghiệm (0 VNĐ), hỗ trợ Camera IP hồng ngoại khi lắp thực tế."],
        ["4. Kênh truyền cảnh báo", "Ntfy.sh Push + Email Gmail SMTP", "9,46", "Miễn phí, cài đặt đơn giản, gửi ngay thông báo đẩy + ảnh/clip MP4 về điện thoại người thân."],
        ["5. CSDL nhật ký", "SQLite3 tích hợp sẵn", "9,26", "1 tệp duy nhất, không cần cài Server ngoài, đã lưu ổn định >280 bản ghi thực tế."],
        ["6. Giao diện giám sát", "Flask Web + Cửa sổ Desktop", "9,39", "Người thân xem qua trình duyệt LAN kết hợp màn hình HUD theo dõi tại chỗ."],
    ],
    col_widths=[2.7, 3.2, 1.0, 5.4],
    highlight_row=0,
)

# Section V
add_section_divider("V", "Thiết kế hệ thống & phần mềm", [
    "Quy trình xử lý khung hình thời gian thực (6 bước).",
    "Các ngưỡng kiểm tra trực quan trong config.py.",
    "Quy trình nhận diện té ngã 4 bước & đếm bất động 4 mức.",
    "Cơ chế Safe Zone, cử chỉ hủy & Privacy Mode.",
], 12)

s13 = prs.slides.add_slide(BLANK)
add_header(s13, "V.1. Quy trình phát hiện té ngã 4 bước & Bất động 4 mức", 13)
add_card(s13, 0.5, 1.05, 6.0, 5.7, "4 bước nhận diện té ngã (Chống báo nhầm)", [
    "Bước 1 — Đứng thẳng: Tư thế sinh hoạt bình thường.",
    "Bước 2 — Đang rơi: Cơ thể hạ thấp nhanh bất thường.",
    "Bước 3 — Nằm sàn: Thân người nằm ngang (góc nghiêng dưới 48°).",
    "Bước 4 — Xác nhận ngã: Nằm yên trên sàn từ 3,0 giây trở lên.",
    "Chống báo nhầm: Ngồi phịch xuống ghế lưng vẫn thẳng (72–76°) hoặc tự đứng dậy trước 3 giây → hệ thống tự hủy cảnh báo.",
])
add_card(s13, 6.8, 1.05, 6.0, 2.75, "Đếm nằm bất động 4 mức cảnh báo", [
    "Khi nằm gần như đứng yên: 3s (Thấp) → 6s (Trung bình) → 10s (Cao) → 15s (Nguy kịch).",
    "Nếu bất động ngay sau khi ngã, hệ thống tự động nâng lên mức khẩn cấp hơn.",
], header_color=AMBER)
add_card(s13, 6.8, 4.0, 6.0, 2.75, "Safe Zone, Cử chỉ hủy & Privacy Mode", [
    "Safe Zone: Tự động bỏ qua khi người dùng nằm ngủ trên giường/sofa.",
    "Privacy Mode: Ẩn toàn bộ nền đen tuyệt đối, chỉ giữ lại bộ khung xương.",
], header_color=BLUE, bg_color=BLUE_BG)

# Section VI
add_section_divider("VI", "Thử nghiệm hệ thống", [
    "Bộ kịch bản tự động scripts/run_experiments.py xuất bảng Excel chuẩn.",
    "Đo hiệu năng FPS/độ trễ theo độ phân giải và mức sáng môi trường.",
    "50 phép đo định lượng (5 trường hợp × 10 lần) đối chiếu Baseline.",
], 14)

s15 = prs.slides.add_slide(BLANK)
add_header(s15, "VI.1. Đối chiếu 50 phép đo định lượng vs Baseline", 15)
add_table(
    s15, 0.5, 1.05, 12.3, 5.1,
    ["Kịch bản đo (5 trường hợp × 10 lần = 50 phép đo)", "HealthGuard AI", "Baseline (1-frame)", "Motion-Only", "Ghi chú kiểm chứng"],
    [
        ["TH1: Ngã gục đột ngột nằm sàn ≥ 3,0s", "100% (10/10)", "100% (10/10)", "0%", "Xác nhận sau 3,0s, tin cậy 85%"],
        ["TH2: Ngồi phịch nhanh / cúi nhặt (lưng 72–78°)", "0% báo giả (10/10)", "100% báo giả", "80% báo giả", "Chặn nhờ kiểm tra góc nằm < 48°"],
        ["TH3: Trượt ngã nhẹ, tự đứng dậy < 3,0s", "0% báo giả (10/10)", "100% báo giả", "Không lọc", "Lọc hồi phục trong 0,90–2,00s"],
        ["TH4: Nằm bất động sàn (3s – 20s)", "100% (10/10)", "100% tức thời", "0%", "Lên đủ 4 bậc tới Nguy kịch (95%)"],
        ["TH5: Nằm ngủ trong Safe Zone giường", "0% báo giả (10/10)", "100% báo giả", "0%", "Chặn báo giả, không làm phiền"],
        ["Tổng hợp độ chính xác (50 phép đo)", "100,0% (50/50)", "40,0% (20/50)", "20,0%", "21,0–33,1 FPS / 0 VNĐ phần cứng"],
    ],
    col_widths=[4.1, 2.0, 2.0, 1.6, 2.6],
    highlight_last=True,
)

# Section VII
add_section_divider("VII", "Thực nghiệm thực tế", [
    "Chạy thực nghiệm trên laptop + webcam thật với 4 kịch bản điển hình.",
    "Kiểm chứng HUD thời gian thực (33 khớp, góc nghiêng θ, rủi ro, FPS).",
    "Đính kèm video demo end-to-end (demo_end_to_end.mp4).",
], 16)

s17 = prs.slides.add_slide(BLANK)
add_header(s17, "VII.1. Hình ảnh chạy thực nghiệm 4 trạng thái hệ thống (HUD)", 17)
demos = [
    ("1. Bình thường (UPRIGHT, 88°, 29,8 FPS)", "demo_normal.jpg", 0.55, 1.02),
    ("2. Té ngã đột ngột (FALL critical 94%, 23°)", "demo_fall.jpg", 6.8, 1.02),
    ("3. Bất động trên sàn (IMMOBILITY critical 91%, 16°)", "demo_immobility.jpg", 0.55, 4.02),
    ("4. Chế độ riêng tư (Privacy Mode, 33,1 FPS)", "demo_privacy.jpg", 6.8, 4.02),
]
for title, fname, x, y in demos:
    add_card(s17, x, y, 5.95, 2.85, title, [])
    p = IMG_DIR / fname
    if p.exists():
        s17.shapes.add_picture(str(p), Inches(x + 1.05), Inches(y + 0.48), height=Inches(2.25))

# Section VIII
add_section_divider("VIII", "Kết luận & Hướng phát triển", [
    "Tổng kết kết quả đạt được trên 3 phương diện: Lý thuyết, Thực hành, Nhóm.",
    "Đánh giá mức độ hoàn thành (~90% mục tiêu) & 2 hạn chế thực tế.",
    "4 hướng nâng cấp: Camera IR, định vị y tế, Edge AI, Multi-Person.",
], 18)

s19 = prs.slides.add_slide(BLANK)
add_header(s19, "VIII.1. Kết luận & Hướng phát triển", 19)
add_card(s19, 0.5, 1.05, 6.0, 5.7, "Kết luận chung (Đạt ~90% mục tiêu)", [
    "Hoàn thành phần mềm HealthGuard AI chạy 21,0–33,1 FPS thuần CPU, đạt 50/50 (100%) kịch bản kiểm thử và >280 log trong SQLite.",
    "Đầy đủ tính năng: MediaPipe Pose Full + EfficientDet-Lite0, FSM 4 bước, neo bất động 4 bậc, Safe Zone, Privacy Mode, Ntfy.sh + Email.",
    "Hạn chế: Không nhận diện nhân vật hoạt hình/người que; cần đèn IR nếu phòng tắt tối hoàn toàn (<15% sáng).",
])
add_card(s19, 6.8, 1.05, 6.0, 5.7, "4 Hướng phát triển tương lai", [
    "1. Kết hợp Camera IP hồng ngoại (Night Vision) để giám sát ban đêm <15% ánh sáng.",
    "2. Mở rộng định vị cơ sở y tế gần nhất (AUTO_FIND_FACILITIES) & tích hợp Telegram Bot.",
    "3. Tối ưu TFLite chạy 24/24 trên Raspberry Pi 5 hoặc NVIDIA Jetson Orin Nano.",
    "4. Hỗ trợ theo dõi đồng thời nhiều người (MAX_POSES > 1) bằng Multi-Person Tracking.",
], header_color=BLUE, bg_color=BLUE_BG)

# Closing (placed cleanly in the white right panel next to the HUST red panel)
s20 = prs.slides.add_slide(BLANK)
add_bg(s20, "bg_closing.png")
ctb1 = s20.shapes.add_textbox(Inches(5.05), Inches(2.25), Inches(7.9), Inches(0.8))
p1 = ctb1.text_frame.paragraphs[0]
p1.alignment = PP_ALIGN.CENTER
p1.text = "XIN CHÂN THÀNH CẢM ƠN!"
p1.font.name = "Arial"
p1.font.size = Pt(28)
p1.font.bold = True
p1.font.color.rgb = CRIMSON

ctb2 = s20.shapes.add_textbox(Inches(5.05), Inches(3.12), Inches(7.9), Inches(0.55))
p2 = ctb2.text_frame.paragraphs[0]
p2.alignment = PP_ALIGN.CENTER
p2.text = "Thầy/Cô và các bạn đã lắng nghe phần trình bày"
p2.font.name = "Arial"
p2.font.size = Pt(16)
p2.font.bold = True
p2.font.color.rgb = DARK_TEXT

crule = s20.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(6.9), Inches(3.82), Inches(4.2), Inches(0.05))
crule.fill.solid()
crule.fill.fore_color.rgb = AMBER
crule.line.fill.background()

ctb3 = s20.shapes.add_textbox(Inches(5.05), Inches(4.10), Inches(7.9), Inches(0.95))
tf3 = ctb3.text_frame
tf3.word_wrap = True
p3 = tf3.paragraphs[0]
p3.alignment = PP_ALIGN.CENTER
p3.text = "404 NOT FOUND (Nhóm 6) — Lớp ET LUH 01 K71 (ET2000Q)\nTrường Điện – Điện tử, Đại học Bách khoa Hà Nội"
p3.font.name = "Arial"
p3.font.size = Pt(12.5)
p3.font.color.rgb = MUTED

prs.save(str(OUT_PPTX))
print(f"Saved {OUT_PPTX} ({len(prs.slides)} slides)")
