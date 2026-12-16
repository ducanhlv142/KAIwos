# Tiến độ nâng cấp KAIwos

Đặc tả: `docs/noi-bo/DAC_TA_NANG_CAP.md` (chỉ trên máy nội bộ).

## Giai đoạn 0 – Nền (nhánh `feat/nen`, chờ duyệt, cập nhật 16/12/2026)

Đã xong:
- `CLAUDE.md` bản gọn; bản cũ ở `docs/CLAUDE_v1.md`.
- Nâng cấp schema theo phiên bản (`db/migrate.py`): sao lưu, transaction, đếm bản ghi. Schema v2 thêm `llm_usage`.
- Dữ liệu về `output/` theo `paths.output`; `data/` cũ được sao chép sang rồi kiểm tra, không xoá.
- Kết quả mới nằm trong `output/<dự án>/`; lượt chạy cũ vẫn hiện.
- Ghi token mỗi lần gọi LLM, in tổng cuối lệnh và trên giao diện.
- 129 test pass.

Quyết định tự chọn:
- Mô hình embedding (`data/models`) và dữ liệu OCR (`data/tessdata`) giữ nguyên chỗ: là công cụ tải lại được.
- Giá trị mặc định cũ `paths.db/raw/vectorstore` trong `settings.yaml` được bỏ qua.
- Bản đặc tả được chép vào `docs/noi-bo/`.

Chưa kiểm tra:
- Số token với `claude -p` thật (token đăng nhập Claude CLI đã hết hạn, lỗi 401).

## Còn mở

- 8 lỗi ở mục 3 của đặc tả: đã đọc code xác nhận; lỗi 8 đã sửa ở Giai đoạn 0. Lỗi 1, 2, 3, 6 thuộc Giai đoạn 1;
  lỗi 4 Giai đoạn 2; lỗi 5 Giai đoạn 3; lỗi 7 Giai đoạn 5. Viết test tái hiện trước khi sửa.
- Văn bản pháp luật chưa được nạp và xác minh hiệu lực.

## Cần người dùng cung cấp

- Giai đoạn 1: tỷ giá và nguồn tỷ giá khi có giá ngoại tệ (nếu có quy định nội bộ).
- Giai đoạn 2: datasheet/manual thiết bị, tiêu chuẩn có bản quyền mà công ty được dùng.
