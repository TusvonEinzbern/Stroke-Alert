/**
 * Google Apps Script — Tự động tạo Google Form khảo sát giống hệt trong Báo cáo HealthGuard AI
 * Hướng dẫn chạy:
 * 1. Truy cập https://script.google.com -> "New project" (Dự án mới)
 * 2. Trong file Mã.gs, nhấn Ctrl+A -> xóa hết code mặc định -> dán toàn bộ đoạn mã này vào -> Lưu (Ctrl+S)
 * 3. Giữ nguyên hàm `myFunction` trên thanh công cụ -> Nhấn "Run" (Chạy) -> Cấp quyền Google Forms
 * 4. Xem link khảo sát (Published URL) và link chỉnh sửa (Edit URL) trong mục "Execution log".
 */
function myFunction() {
  var form = FormApp.create('Khảo sát Nhu cầu Hệ thống Camera AI Phát hiện Sớm Nguy cơ Đột quỵ (HealthGuard AI)');
  form.setDescription(
    'Xin chào anh/chị,\n' +
    'Nhóm 6 — 404 Not Found (Lớp ET LUH 01 K71, Trường Điện – Điện tử, ĐH Bách khoa Hà Nội) ' +
    'đang thực hiện đồ án môn học Nhập môn Kĩ thuật Điện tử – Viễn thông với đề tài: ' +
    '"Hệ thống phát hiện sớm nguy cơ đột quỵ qua camera (HealthGuard AI)".\n' +
    'Rất mong anh/chị dành 1–2 phút trả lời khảo sát ngắn dưới đây để nhóm hoàn thiện sản phẩm sát với nhu cầu thực tế. Xin trân trọng cảm ơn!'
  );
  form.setCollectEmail(false);
  form.setLimitOneResponsePerUser(false);

  // Câu 1: Đối tượng / Hoàn cảnh gia đình
  var q1 = form.addMultipleChoiceItem();
  q1.setTitle('1. Gia đình anh/chị hiện có thuộc nhóm đối tượng nào dưới đây không?')
    .setChoiceValues([
      'Có người cao tuổi sống một mình hoặc ở nhà ban ngày khi con cháu đi làm',
      'Có người thân tiền sử bệnh tim mạch, huyết áp hoặc từng bị đột quỵ',
      'Đang chăm sóc người thân hoặc quan tâm giải pháp cho viện dưỡng lão / phòng khám',
      'Chưa có nhưng quan tâm tìm hiểu giải pháp phòng ngừa cho gia đình'
    ])
    .setRequired(true);

  // Câu 2: Thực trạng giải pháp giám sát hiện tại (Khớp Hình 1.1: 62% / 24% / 14%)
  var q2 = form.addMultipleChoiceItem();
  q2.setTitle('2. Hiện tại gia đình anh/chị đang sử dụng giải pháp nào để theo dõi và phát hiện té ngã cho người lớn tuổi?')
    .setChoiceValues([
      'Chưa sử dụng giải pháp cảnh báo té ngã nào',
      'Chỉ lắp camera an ninh thông thường (chỉ xem lại, không tự báo khi ngã)',
      'Đang dùng đồng hồ thông minh / vòng đeo tay / nút bấm SOS'
    ])
    .setRequired(true);

  // Câu 3: Mức độ sẵn sàng dùng Camera AI không tiếp xúc (Khớp Hình 1.1: 84%)
  var q3 = form.addMultipleChoiceItem();
  q3.setTitle('3. Nếu có một phần mềm chạy trên máy tính kết hợp webcam/camera sẵn có để tự động phát hiện té ngã và gửi cảnh báo về điện thoại (không cần đeo thiết bị), anh/chị có sẵn sàng sử dụng không?')
    .setChoiceValues([
      'Sẵn sàng sử dụng',
      'Phân vân / Cần xem thêm tính năng bảo mật',
      'Không có nhu cầu'
    ])
    .setRequired(true);

  // Câu 4: Mức chi phí phần cứng bổ sung mong muốn (Khớp Hình 1.2a: <500k / 500k-1.5tr / 1.5-3tr / >3tr)
  var q4 = form.addMultipleChoiceItem();
  q4.setTitle('4. Mức chi phí đầu tư phần cứng bổ sung (camera / thiết bị đi kèm) mà anh/chị thấy hợp lý cho hệ thống này?')
    .setChoiceValues([
      'Dưới 500.000 VNĐ (tận dụng tối đa webcam / camera sẵn có)',
      'Từ 500.000 VNĐ – 1.500.000 VNĐ',
      'Từ 1.500.000 VNĐ – 3.000.000 VNĐ',
      'Trên 3.000.000 VNĐ'
    ])
    .setRequired(true);

  // Câu 5: Các chức năng mong muốn (Khớp Hình 1.2b: 98%, 90%, 94%, 82%, 78%, 56%)
  var q5 = form.addCheckboxItem();
  q5.setTitle('5. Những chức năng nào anh/chị mong muốn hệ thống HealthGuard AI phải có? (Có thể chọn nhiều mục)')
    .setChoiceValues([
      'Tự động phát hiện té ngã đột ngột (lọc báo nhầm khi ngồi/cúi)',
      'Phát hiện nằm bất động kéo dài sau khi ngã',
      'Gửi cảnh báo khẩn cấp tức thì về điện thoại / Email',
      'Tự nhận diện giường/sofa (Safe Zone) để không báo nhầm lúc ngủ',
      'Chế độ riêng tư (Privacy Mode: che phông nền, chỉ hiện khung xương)',
      'Lưu video bằng chứng (MP4) và xuất nhật ký sự kiện (CSV/Excel)'
    ])
    .setRequired(true);

  // Câu 6: Góp ý thêm
  var q6 = form.addParagraphTextItem();
  q6.setTitle('6. Anh/chị có lo ngại hoặc góp ý thêm gì về việc lắp đặt camera AI trong nhà (ví dụ: ánh sáng ban đêm, quyền riêng tư, cách nhận thông báo)?')
    .setRequired(false);

  Logger.log('=== TẠO GOOGLE FORM THÀNH CÔNG ===');
  Logger.log('Link gửi đi khảo sát (Published URL): ' + form.getPublishedUrl());
  Logger.log('Link chỉnh sửa & xem kết quả (Edit URL): ' + form.getEditUrl());
}
