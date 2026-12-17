# KAIwos

Hệ thống AI Agent chạy local hỗ trợ phòng dự án VTD (văn phòng Đà Nẵng) trong các gói thầu **AWOS** (Automated Weather Observing System) tại cảng hàng không Việt Nam. Dùng được cho mọi dự án AWOS; AWOS-04 (Đà Nẵng, Liên Khương, Cần Thơ, Vinh – VATM) là dự án đầu tiên.

> Mọi kết quả là **tài liệu nội bộ do AI hỗ trợ soạn, cần người có thẩm quyền rà soát trước khi sử dụng**. Đặc tả đầy đủ nằm trong [CLAUDE.md](CLAUDE.md).

## Ba agent

| Agent | Việc làm | File xuất |
|---|---|---|
| **Agent 1 – Giá hợp đồng** | Gom giá trúng thầu / hợp đồng AWOS 3 năm gần nhất từ file bạn nạp (và URL công khai), chuẩn hoá, thống kê, dựng bảng giá bám bảng kê khối lượng | `A1_Bang_gia_tham_chieu_AWOS.xlsx`, `A1_Bao_cao_tom_tat.docx` |
| **Agent 2 – Chiến lược** | Đối chiếu yêu cầu gói thầu với văn bản pháp luật và hồ sơ năng lực VTD; chỉ đánh giá và đưa yêu cầu, không viết hồ sơ dự thầu | `A2_Danh_gia_va_chien_luoc.docx`, `A2_Checklist_tuan_thu.xlsx` |
| **Agent 3 – Bản chào** | Sinh 3 phương án (tiết kiệm / cân bằng / kỹ thuật cao); giá do công thức Excel tính từ dữ liệu Agent 1, LLM chỉ viết phần nhận định | `A3_Ban_chao_da_phuong_an.xlsx`, `.docx` |

Nguyên tắc xuyên suốt: **không bịa số liệu**. Mỗi dòng giá có nguồn, ngày truy cập, trích dẫn nguyên văn và mức tin cậy (Cao / Trung bình / Thấp); trích dẫn không tìm thấy trong nguồn bị hạ xuống "Thấp". Thiếu dữ liệu thì để trống và ghi "Cần báo giá hãng" / "Cần bổ sung".

## Cài đặt

Yêu cầu: Windows/macOS/Linux, **Python 3.11–3.13** (chưa hỗ trợ 3.14), [uv](https://docs.astral.sh/uv/), tuỳ chọn Tesseract OCR (cho PDF scan, cần gói ngôn ngữ `vie`).

```powershell
git clone https://github.com/ducanhlv142/KAIwos
cd KAIwos
uv venv --python 3.13
uv pip install -e ".[dev,ui]"
copy config\settings.example.yaml config\settings.yaml
copy config\sources.example.yaml config\sources.yaml
copy .env.example .env
```

**Mô hình LLM** (chọn trong `config/settings.yaml`, mục `llm.backend`):
- `claude_cli` (mặc định): dùng Claude Code đã đăng nhập trên máy, **không cần API key**. Cần lệnh `claude` chạy được trong terminal.
- `anthropic_api`: điền `ANTHROPIC_API_KEY` trong `.env`.

Lần đầu dùng kho văn bản pháp luật, mô hình embedding đa ngôn ngữ được tải vào `data/models`.

Sau mỗi lệnh, KAIwos in số token đã dùng. Dự án đọc tài liệu dài nên **tốn nhiều token**.

## Sử dụng

### Giao diện web

```powershell
.venv\Scripts\streamlit run src/kaiwos/app.py
```

Bốn tab: **Dữ liệu đầu vào** (nạp file), **Chạy agent**, **Dữ liệu giá** (gói thầu đã thu thập), **Kết quả** (tải file đã xuất). Nhập tên dự án và giá gói thầu (nếu có) ở thanh bên.

### Dòng lệnh

```powershell
kaiwos run agent1 --project AWOS-04 --boq "Bang_ke.xlsx"      # giá hợp đồng + bảng giá
kaiwos run agent1 --search --boq "Bang_ke.xlsx"               # tự tìm nguồn giá trên web rồi dựng bảng
kaiwos run agent2 --project AWOS-04 --boq "Bang_ke.xlsx"      # đánh giá và chiến lược
kaiwos run agent3 --project AWOS-04 --boq "Bang_ke.xlsx" --budget 12500000000
kaiwos run all    --project AWOS-04 --boq "Bang_ke.xlsx"      # lần lượt cả ba
```

Kết quả nằm trong `output/<dự án>/YYYY-MM-DD_HHMM_<agent>/`. Các lượt chạy cũ ở `output/` vẫn hiện trong tab **Kết quả**.

### Dữ liệu lưu ở đâu

Mọi dữ liệu hệ thống lưu nằm trong `output/` (đổi bằng `paths.output` trong `config/settings.yaml`):

| Thư mục | Nội dung |
|---|---|
| `output/_he_thong/` | CSDL `kaiwos.db`, bản gốc trang web (`raw/`), kho tìm kiếm văn bản (`vectorstore/`), bản sao lưu (`sao_luu/`) |
| `output/<dự án>/` | Kết quả của từng dự án |

Sao lưu hoặc chuyển máy: chép cả `output/` và `input/`. Nếu máy còn thư mục `data/` kiểu cũ, lần chạy đầu KAIwos **sao chép** CSDL và bản gốc sang `output/_he_thong/`, kiểm tra số bản ghi, và giữ nguyên thư mục cũ. Khi cấu trúc CSDL thay đổi, KAIwos tự sao lưu trước khi nâng cấp.

### Thư mục đầu vào

| Thư mục | Nội dung |
|---|---|
| `input/project/` | BCNCKT, bảng kê khối lượng, HSMT, K0/K1 (đọc K0 trước) |
| `input/company/` | Hồ sơ năng lực VTD / đối tác liên danh |
| `input/legal/` | Văn bản pháp luật đã tải về (Luật Đấu thầu, nghị định, thông tư, quy định khí tượng hàng không) |
| `input/manual/` | File tự tải từ trang cần đăng nhập (KQLCNT, TBMT, hợp đồng) – nguồn ưu tiên cao nhất |

Các thư mục `input/`, `output/`, `data/` và `.env` **không được đưa lên Git** (đã có trong `.gitignore`).

### Dữ liệu giá

Một mức giá chỉ được đưa vào thống kê và đề xuất khi đủ: hãng hoặc model, phạm vi (cảm biến lẻ, bộ, trạm, hệ thống), có hay không gồm phụ kiện và lắp đặt, VAT, loại tiền, thời điểm, và trích dẫn khớp tài liệu. Thiếu thì ghi "Tham khảo" kèm câu hỏi trong `output/<dự án>/B1_du_lieu/Chi_tiet_gia.xlsx`. Chỉ gộp các giá cùng thiết bị, cùng phạm vi, cùng đơn vị, cùng cơ sở VAT.

```powershell
kaiwos price report                  # xuất Chi_tiet_gia.xlsx từ dữ liệu đang có
kaiwos price reextract               # bóc lại đơn giá cũ từ bản gốc (gọi Claude, tốn token)
kaiwos price research                # tìm thêm trên web cho giá có nguồn công khai (không gửi giá, tên dự án)
kaiwos price rate show               # tỷ giá đang dùng
kaiwos price rate set USD 26000 --note "theo HSMT"
kaiwos price rate auto USD           # quay về tỷ giá Vietcombank
```

Giá ngoại tệ được quy đổi theo tỷ giá bán ra của Vietcombank tại thời điểm chạy; sửa tay được (lệnh trên hoặc tab **Dữ liệu giá**) và bản sửa tay được giữ.

### Kho thiết bị và kho tiêu chuẩn

Bỏ datasheet, manual vào `input/equipment/`, văn bản tiêu chuẩn vào `input/standards/` (hoặc nạp ở giao diện).

```powershell
kaiwos equipment ingest                      # đọc file mới (gọi Claude)
kaiwos equipment search --vendor Vaisala --device "cảm biến gió"   # tải datasheet công khai rồi đọc
kaiwos equipment find --model WS100 --name accuracy              # kèm file và số trang
kaiwos standards ingest
kaiwos standards find --device "cảm biến gió"
kaiwos standards confirm "ICAO Doc 9837"     # chỉ chạy khi người có thẩm quyền đã kiểm tra phiên bản
```

Mỗi lượt đọc tối đa 20 đoạn (`--max-chunks`), chạy lại để đọc tiếp. File ra: `B1_du_lieu/Kho_thiet_bi.xlsx`, `Kho_tieu_chuan.xlsx`. Tài liệu có bản quyền (ICAO, ISO) không được tự tải, bạn tự nạp bản mình có quyền dùng.

### Đối chiếu yêu cầu kỹ thuật

```powershell
kaiwos match read input/project/BCNCKT.pdf          # trích yêu cầu (gọi Claude), lập ma trận
kaiwos match read input/project/HSMT.pdf --hsmt     # đọc HSMT
kaiwos match confirm HSMT.pdf                       # bạn xác nhận đây là HSMT chính thức
kaiwos match report                                 # lập lại ma trận sau khi nạp thêm datasheet
```

Claude chỉ trích yêu cầu; so ngưỡng và đổi đơn vị do code làm. "Đạt" luôn kèm trang datasheet; khác điều kiện đo hoặc không chắc thì ghi "Chưa rõ". Chưa xác nhận HSMT thì mọi file ghi "Phân tích sơ bộ theo BCNCKT". File ra: `B1_du_lieu/Ma_tran_dap_ung_ky_thuat.xlsx`, `Khac_biet_BCNCKT_HSMT.xlsx`. Nên dùng bản PDF để có số trang.

### Đối thủ và phương án cạnh tranh

Bỏ tài liệu về đối thủ vào `input/competitors/` (hoặc nạp ở giao diện).

```powershell
kaiwos compete run          # đọc file mới, phân tích, xuất file (gọi Claude)
kaiwos compete search       # tìm thông tin công khai về các đối thủ đã biết
kaiwos compete report       # xuất lại file, không gọi Claude
```

File ra: `B2_chien_luoc/Chien_luoc_canh_tranh.docx`, `So_sanh_doi_thu.xlsx`. Đòn nào không có sự kiện làm căn cứ thì ghi "Không dùng được". Tiêu chí đề nghị mà trong kho chỉ một hãng đáp ứng thì bị gắn cảnh báo hạn chế cạnh tranh.

### Phương án hồ sơ thầu và giá

```powershell
kaiwos plans run             # lập và so tối đa 10 phương án (nhờ Claude viết cách viết hồ sơ)
kaiwos plans run --no-llm    # không gọi Claude
```

Cần: bảng kê `input/project/bang_ke.xlsx`, datasheet trong kho, ma trận đối chiếu; giá vốn đặt ở `input/project/gia_von.xlsx` (cột "Giá vốn" cùng "Hạng mục" hoặc "Hãng" + "Model"). File ra: `Phuong_an_ho_so/`, `B3_gia/`. Bản nháp yêu cầu báo giá (`..._NHAP.docx`) mỗi hãng một file, không có giá vốn, lợi nhuận hay hãng khác; đọc lại trước khi gửi.

### Tuyên bố đáp ứng

Cần đủ ba thứ, thiếu thứ nào lệnh sẽ nói: HSMT đã xác nhận (`kaiwos match confirm`), một phương án đã duyệt, và một file mẫu `.docx` của dự án tương tự trong `input/templates/`.

```powershell
kaiwos plans approve PA01
kaiwos statement make
```

Nếu mẫu có cột không nhận ra, lệnh in danh sách cột; xác nhận bằng `--cot "1=stt,2=yeu_cau,3=chao,4=model,5=ket_qua"`. File ra ở `Tuyen_bo_dap_ung/` (mỗi lần một phiên bản mới, `_NHAP` là còn thiếu), kèm file Excel truy vết. Tên riêng của dự án cũ mà hệ thống không tự nhận ra thì khai trong file cùng tên với mẫu, đuôi `.yaml`: `cu: ["..."]`. Đọc lại toàn bộ trước khi nộp.

### Văn bản pháp luật

```powershell
kaiwos legal ingest     # nạp input/legal vào kho tìm kiếm
kaiwos legal check      # xem tình trạng hiệu lực từng văn bản
```

Một văn bản chỉ được Agent 2 dẫn làm căn cứ khi **người có thẩm quyền đã xác nhận hiệu lực** (có ngày kiểm tra, quá 30 ngày sẽ cảnh báo). Chưa xác nhận thì kết luận ghi "CẦN KIỂM TRA".

### Rà soát cuối ngày và cải tiến prompt

KAIwos không huấn luyện mô hình; chất lượng tăng nhờ dữ liệu tích luỹ và chỉnh prompt sau mỗi buổi rà soát.

```powershell
kaiwos review --date 2026-12-09         # sinh Ra_soat_cuoi_ngay_<ngày>.xlsx để điền
kaiwos feedback import <file đã điền>   # nạp nhận xét vào DB
kaiwos prompt update agent1             # đề xuất diff prompt; chỉ ghi sau khi bạn duyệt
kaiwos golden add <tên> --input <file> --expected <json>   # lưu ca chuẩn đã duyệt đúng
kaiwos golden run                       # chạy lại ca chuẩn để chắc không làm hỏng kết quả cũ
```

Mỗi lần sửa prompt tăng phiên bản và ghi vào `prompts/CHANGELOG.md`.

## Về nguồn dữ liệu web

**Tự tìm (`--search`, hoặc ô đánh dấu trên giao diện):** Claude đã đăng nhập trên máy được cấp đúng hai công cụ tìm và đọc web để đề xuất đường dẫn (cần `llm.backend: claude_cli`, mất vài phút). KAIwos tự tải lại từng trang, lưu bản gốc vào `data/raw/` rồi mới trích số liệu có đối chiếu nguyên văn. Câu lệnh gửi đi chỉ chứa từ khoá chung, không có tên dự án hay dữ liệu nội bộ. Báo chí và trang tổng hợp được xếp tối đa "Trung bình". Gói chưa rõ ngày phê duyệt không vào Bảng A và được liệt kê trong cảnh báo.

Bộ thu thập tôn trọng `robots.txt`, giãn cách yêu cầu, và **không vượt captcha, không đăng nhập hộ**. Trang cần đăng nhập, captcha, lỗi 401/403/429 hoặc cần JavaScript sẽ được ghi vào sheet "Nguồn không truy cập được"; hãy tự tải file về và thả vào `input/manual/`.

## Giới hạn hiện tại

- Kho giá còn mỏng: mỗi hạng mục có ít mẫu thì ba phương án của Agent 3 gần như trùng giá; hạng mục chưa có mẫu không được tính vào tổng.
- PDF scan được OCR (tự xoay trang bảng nằm ngang, đọc thêm một lượt sau khi xoá đường kẻ), nhưng số và mã hiệu đọc từ bản scan vẫn cần đối chiếu bản gốc.
- Bảng C ghép đơn giá theo loại thiết bị khi tên không giống nhau; cần xác nhận tương đương cấu hình và tình trạng VAT ghi ở cột căn cứ.
- Danh mục văn bản pháp luật (`config/legal_registry.yaml`) chưa có văn bản nào được xác nhận hiệu lực.
- AWOS-04 chưa có HSMT nên chưa có giá gói thầu; nhập ở thanh bên hoặc `--budget` khi có.
- File Excel/Word xuất ra đã kiểm tra bằng thư viện đọc lại, chưa mở bằng Excel/Word thật.
- Ba phương án Agent 3 hiện khác nhau ở mức giá tham chiếu (thấp / trung vị / cao); khác biệt cấu hình thiết bị mới là mô tả định tính cần xác nhận kỹ thuật.

## Phát triển

```powershell
.venv\Scripts\python -m pytest -q
```

Cấu trúc: `src/kaiwos/{readers,writers,db,agents,collectors,legal,pricing,review,llm}`, `prompts/` (prompt từng agent, có phiên bản), `config/`, `tests/`. Mỗi bước phát triển nằm trên nhánh `feat/<tên>`, test pass mới merge vào `main`.
