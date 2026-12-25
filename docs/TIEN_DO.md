# Tiến độ nâng cấp KAIwos

Đặc tả: `docs/noi-bo/DAC_TA_NANG_CAP.md` (chỉ trên máy nội bộ).

## Giai đoạn 0 – Nền (đã duyệt và merge vào main ngày 16/12/2026)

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

## Giai đoạn 1 – Bóc tách giá (đã merge vào main ngày 16/12/2026)

Đã xong:
- Schema v3: đơn giá lưu giá gốc và tiền tệ kèm hãng, model, phạm vi, VAT, loại giá, vị trí; bảng `fx_rates`, `price_search`.
- Trạng thái và nhóm tương đương do code quyết định (`pricing/records.py`); Bảng B, C chỉ dùng giá "Dùng được" trong 3 năm.
- `B1_du_lieu/Chi_tiet_gia.xlsx`; lệnh `kaiwos price report | reextract | research | rate`.
- Prompt Agent 1 v0.2.

Quyết định: tỷ giá bán ra Vietcombank tại thời điểm chạy, người dùng sửa được (người dùng chốt 16/12/2026).
Tự chọn: cần "hãng hoặc model" là đủ; file Chi_tiet_gia có thêm sheet `Tom_tat` và `Ty_gia`; chỉ tìm web cho giá
lấy từ trang công khai.

Kết quả trên dữ liệu thật: bóc lại 3 nguồn được 23 đơn giá, **0 giá "Dùng được"** (hợp đồng không nêu phạm vi và
lắp đặt theo dòng; 19/23 trích dẫn không khớp nguyên văn do bảng scan OCR).

Còn mở: chưa có cách để người dùng xác nhận/bổ sung trường thiếu; `kaiwos price research` mới thử bằng dữ liệu giả lập.

## Giai đoạn 2 – Kho thiết bị và kho tiêu chuẩn (đã merge vào main ngày 16/12/2026)

Đã xong:
- Tải được PDF từ web (nguyên byte, giới hạn 30 MB); tên file gốc kèm mã băm URL.
- Schema v4: `documents`, `equipment_params`, `standard_clauses`. Số trang do code tìm theo trích dẫn.
- `kaiwos equipment|standards` (ingest, search, find, report; standards confirm), tab "Thiết bị & tiêu chuẩn".
- Danh mục `config/standards_registry.yaml`: 7 tiêu chuẩn, đều "chưa xác minh" (mới tra web sơ bộ).

Đã thử: test tự động; chạy Claude thật với tài liệu giả lập (2 datasheet, 1 manual, 1 tiêu chuẩn).
Chưa thử: datasheet thật; `search` thật trên mạng; bảng thông số phức tạp hoặc bản scan.
Chưa làm: chỉ ra điều khoản tương ứng khi BCNCKT viện dẫn Annex 3 bản cũ (làm cùng Giai đoạn 3, cần cả hai bản).

## Giai đoạn 3 – Đối chiếu yêu cầu kỹ thuật (đã merge vào main ngày 16/12/2026)

Đã xong:
- Schema v5: `requirement_docs`, `requirements`. Đọc hết tài liệu, dừng thì báo tới đâu và chạy tiếp được.
- So ngưỡng bằng code (`match/compare.py`), mã yêu cầu ổn định, chế độ BCNCKT/HSMT, bảng khác biệt.
- `kaiwos match read | confirm | report`; mục "Đối chiếu" trong tab Thiết bị & tiêu chuẩn.
- Sửa: Agent 2 đọc hết tài liệu (bỏ giới hạn 12 đoạn) và cảnh báo khi cắt; bảng trong DOCX không còn bị bỏ qua.

Kết quả trên BCNCKT thật: đọc hết, 450 yêu cầu (27 lần gọi Claude); kho chưa có datasheet nên mọi dòng "Chưa rõ".
Bản trích đó dùng prompt cũ (coi đơn vị, tên đại lượng là điều kiện); đã sửa và thử lại một đoạn. Cần chạy lại bằng
`kaiwos match read <file> --again`. Khoảng 1/3 trích dẫn không khớp nguyên văn do bảng bị lệch cột trong bản .txt.

Còn mở: điều kiện đo tiếng Việt/tiếng Anh không tự khớp (ra "Chưa rõ" để người quyết); chưa nối điều khoản
Annex 3 cũ với bản mới; dòng cảnh báo BCNCKT mới có ở file đối chiếu, chưa thêm vào file của Agent 1–3.

## Giai đoạn 4 – Đối thủ và phương án cạnh tranh (đã merge vào main ngày 17/12/2026)

Đã xong:
- Schema v6: `competitor_facts`, `tactics`, `b2_notes`. Sự kiện lấy từ gói thầu đã thu thập, file nạp, web công khai.
- Code tính mức giảm giá, kiểm căn cứ từng đòn, đếm số hãng đáp ứng tiêu chí đề nghị; đủ 8 nhóm đòn.
- `kaiwos compete run | search | report`; mục "Đối thủ" trong tab Thiết bị & tiêu chuẩn.
- Sửa: chỉ tải đường dẫn tới máy chủ công khai (kho và tìm bổ sung giá).

Chưa thử: chạy Claude thật (đăng nhập CLI hết hạn, lỗi 401), `compete search` trên mạng.

## Giai đoạn 5 – Phương án hồ sơ thầu và giá (đã merge vào main ngày 17/12/2026)

Đã xong:
- Schema v7 `plan_runs` (khoá dữ liệu, chạy tiếp được). `plans/engine.py` lập, chấm, chọn bằng code; thang 45/25/20/10
  trong `settings.yaml`; xếp hạng chỉ theo giá; thử đổi trọng số ±10.
- `kaiwos plans run`; ô "Phương án" trong tab Luồng làm việc. File: `Phuong_an_ho_so/`, `B3_gia/`.

Tự quyết: giá vốn lấy từ `input/project/gia_von.xlsx`; biên lợi nhuận 15%, sàn 8%; bản nháp báo giá mỗi hãng một file.
Chưa làm: tự đọc phương pháp đánh giá trong HSMT (phải khai trong `settings.yaml`); chưa xét tương thích giữa thiết bị.
Trên dữ liệu thật: chưa có datasheet và giá vốn nên chỉ ra ít phương án, đều chưa kết luận được.

## Giai đoạn 6 – Tuyên bố đáp ứng (đã merge vào main ngày 17/12/2026)

Đã xong:
- Schema v8 `plan_approvals`; `kaiwos plans approve`, `kaiwos statement make`; ô "Tuyên bố đáp ứng" trong tab Luồng làm việc.
- Nhân bản mẫu, nhận cột theo tiêu đề, ghi "Đáp ứng" chỉ khi ma trận Đạt, rà dữ liệu dự án cũ, file Excel truy vết.
- Sửa lỗi giai đoạn 3: hai thiết bị cùng ngưỡng bị gộp mất một dòng yêu cầu.

Tự quyết: phương án phải lập theo HSMT mới dùng được; ảnh trong thân mẫu bị xoá hết; dòng sau bảng dữ liệu cũ bị bỏ.
Mới thử bằng mẫu giả lập; chưa có HSMT và mẫu thật.

## Giai đoạn 7 – Giao diện và README (đã merge vào main ngày 17/12/2026)

Đã xong:
- `src/kaiwos/flow.py`: trạng thái năm bước, chế độ BCNCKT/HSMT, baseline, token (chỉ đọc dữ liệu).
- Tab "Luồng làm việc" đứng đầu: mỗi bước có nút chạy, file tải về, mục "Còn chưa rõ"; hàng chỉ số thêm Căn cứ, Baseline, Token.
- README viết lại cho người không biết code, có mục token đo từ cơ sở dữ liệu thật. Lệnh CLI cũ giữ nguyên.

Chưa làm: nạp datasheet và đọc yêu cầu vẫn chỉ có ở dòng lệnh (giao diện chỉ nhắc lệnh); token của phân tích đối thủ, đọc datasheet, viết lời phương án chưa đo.

## Còn mở

- 8 lỗi ở mục 3 của đặc tả: đã đọc code xác nhận; lỗi 8 đã sửa ở Giai đoạn 0. Lỗi 1, 2, 3, 6 thuộc Giai đoạn 1;
  lỗi 4 Giai đoạn 2; lỗi 5 Giai đoạn 3; lỗi 7 Giai đoạn 5. Viết test tái hiện trước khi sửa.
- Văn bản pháp luật chưa được nạp và xác minh hiệu lực.

## Cần người dùng cung cấp

- Giai đoạn 1: tỷ giá và nguồn tỷ giá khi có giá ngoại tệ (nếu có quy định nội bộ).
- Giai đoạn 2: datasheet/manual thiết bị, tiêu chuẩn có bản quyền mà công ty được dùng.

## Giá theo bảng tính lãi của công ty (21/12/2026, nhánh feat/bang-tinh-lai)

- `gia_von.xlsx` có sheet `Cal` và `P&L` thì tính giá theo đúng công thức trong file; xuất `Gia_cho_Sales.xlsx` gồm hai sheet có công thức sống.
- Đã đối chiếu với một bảng thật: giá chào, tổng chi phí, lãi tính toán khớp. Chưa chạy với bảng giá gói AWOS (chưa có).
- Tab "Bảng tính lãi" trên web: tính ngay, xuất vào đúng file mẫu BTL. Đã đối chiếu bằng Excel với file thật. Chưa có bảng giá gói AWOS để chạy thật.

## File tổng hợp dùng chung (25/12/2026, đã merge vào main)

- `Danh_muc_cam_bien.xlsx`: mỗi hãng, model một dòng, không tốn token. (`Ho_so_doi_thu.xlsx` đã bỏ, xem mục dưới.)

## So sánh với hãng đối thủ (25/12/2026, đã merge vào main)

Đổi cách hiểu theo người dùng: **đối thủ là hãng sản xuất thiết bị**, so kỹ thuật là chính; **nhà thầu chỉ so về giá**.

- Schema v10: `project_settings` (hãng, model mình chào của từng dự án), cột ngưỡng cho điều khoản tiêu chuẩn.
- `config/hang_san_xuat.yaml` + `kho/vendors.py`: 26 hãng theo ba nhóm (thêm 3 hãng phụ trợ để gộp tên), gộp cách viết tên, công ty mẹ (AWI thuộc ADB SAFEGATE nên không phải đối thủ của nhau).
- Dòng trống hãng: lấy theo model trong cùng tài liệu; chỉ biết hãng của cả tài liệu thì ghi "(theo tài liệu)" và chỉ để tham khảo.
- `compete/hang.py`: so theo yêu cầu dự án, tiêu chuẩn, thông số hai hãng; điểm mạnh, điểm yếu, gợi ý model khác của hãng mình; giá không có thì để trống.
- `match/compare.py`: xét từng giá trị datasheet; hiểu 0–359°, cấp IP, điện áp, Serial gồm RS-232/422/485, quy đổi trong ngoặc, sai số hai mức ("0,1 m/s hoặc 2%, lấy số lớn").
- Thông số ghi chung cả dòng sản phẩm (WMT700): lưu tên dòng ở cột `series`, tính cho từng model nêu trong cùng tài liệu.
- `compete/nha_thau.py`: bảng giá nhà thầu, `Gia_nha_thau.xlsx`; không gọi LLM. Prompt `b2_canh_tranh` v0.2.
- **Không mặc định hãng nào là của mình**: chọn theo từng dự án, chưa chọn thì dừng trước khi gọi Claude. Phân tích cạnh tranh ghi kèm hãng, đổi hãng hoặc phân tích bản cũ (coi nhà thầu là đối thủ) thì không dùng lại.
- Phương án hồ sơ chỉ lấy thiết bị của hãng đã chọn; loại chưa có datasheet của hãng đó thì lấy hãng khác kèm cảnh báo.
- Đã chạy thật trên bản sao dữ liệu: Vaisala WMT700 (95 thông số, 42.000 token), 1 giá niêm yết, 18 điều khoản tiêu chuẩn, 1 lần phân tích; thử cả hai chiều AWI và Vaisala.
- Còn lại: đọc nốt 21 tài liệu thiết bị; tìm datasheet các hãng và loại cảm biến khác; xác nhận hiệu lực tiêu chuẩn.

## Biến thể của model không đạt (25/12/2026, đã merge vào main)

Lỗi: phương án chọn "2040 Option 1" trong khi model gốc 2040 không đạt dải đo gió, vì biến thể bị xét như một máy không có số liệu.

- `equipment.by_version`: biến thể mang theo số của model gốc ở thông số nó không có số riêng; ma trận, phương án và Tuyên bố đáp ứng dùng chung.
- Số mượn của model gốc: không đạt thì biến thể không đạt; đạt thì chỉ "Có điều kiện", cần hãng xác nhận. Tên gần giống (2040 và 2040C) vẫn là hai model khác nhau.
- Các máy cùng số yêu cầu chưa rõ: chọn máy có nhiều thông số đã ghi đạt hơn, trước đây theo thứ tự chữ cái.
- Chạy lại trên bản sao dữ liệu AWOS-04: 9 phương án đều chuyển sang 2041C, không còn phương án nào chọn máy không đạt.
