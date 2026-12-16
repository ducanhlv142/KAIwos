# KAIwos — PROMPT CHO CLAUDE CODE

**KAIwos** — hệ thống AI Agent hỗ trợ đấu thầu AWOS (VTD)  
Repo: https://github.com/ducanhlv142/KAIwos

> Dán toàn bộ nội dung dưới đây vào Claude Code (nên lưu thành `CLAUDE.md` ở thư mục gốc dự án để mọi phiên sau đều đọc lại).

---

## 0. VAI TRÒ VÀ MỤC TIÊU

Bạn là kỹ sư phần mềm kiêm chuyên viên đấu thầu thiết bị hàng không. Hãy xây dựng một **hệ thống AI Agent chạy local** (Python) phục vụ phòng dự án VTD (văn phòng Đà Nẵng) cho các gói thầu **AWOS (Automated Weather Observing System)** tại các cảng hàng không Việt Nam, dự án đầu tiên áp dụng là **AWOS-04** (Đà Nẵng, Liên Khương, Cần Thơ, Vinh — chủ đầu tư VATM, BCNCKT số 1187B/AEC-BCNCKT).

Hệ thống gồm 2 agent bắt buộc + 1 agent đề xuất thêm:

| Agent | Nhiệm vụ |
|---|---|
| **Agent 1 – Giá hợp đồng** | Thu thập thông tin giá trúng thầu / giá hợp đồng AWOS của các nhà thầu tại VN trong **3 năm gần nhất** (tính ngược từ ngày chạy), chuẩn hoá và dựng **cấu trúc bảng giá dự thầu tối ưu** bám theo bảng kê khối lượng BCNCKT. |
| **Agent 2 – Chiến lược** | **Đánh giá gói thầu và đề xuất chiến lược dự thầu** căn cứ các văn bản quy phạm pháp luật về đấu thầu hiện hành + tiêu chuẩn ngành (ICAO/WMO/quy định khí tượng hàng không VN). Agent này **chỉ đánh giá và đưa yêu cầu**, không tự viết hồ sơ dự thầu. |
| **Agent 3 – Bản chào đa phương án** (đề xuất) | Từ kết quả Agent 1 + 2, sinh **bản chào giá có nhiều phương án** (VD: phương án tiết kiệm / cân bằng / kỹ thuật cao) để lãnh đạo chọn. |

Yêu cầu cốt lõi: **đọc được file đầu vào** và **xuất được file đầu ra** (xem mục 3, 4). Mọi số liệu phải có nguồn; không có nguồn thì ghi rõ "chưa xác minh", tuyệt đối không bịa.

---

## 1. NGUYÊN TẮC BẮT BUỘC (áp dụng cho mọi agent)

1. **Không bịa số liệu, mã hiệu, số văn bản.** Mỗi dòng dữ liệu phải có: URL/tên file nguồn, ngày truy cập, đoạn trích ngắn làm bằng chứng, **mức tin cậy** (Cao / Trung bình / Thấp) và lý do.
2. **Trang không truy cập được** (cần đăng nhập, captcha, lỗi, file scan không đọc được) → ghi vào danh sách "Nguồn không truy cập được" kèm lý do. **Không vượt captcha, không dùng tài khoản của người khác, không scrape vi phạm điều khoản site.** Nếu site cần đăng nhập → dừng, ghi log, cho phép người dùng tự tải file về và nạp vào thư mục `input/manual/`.
3. **Không trộn dữ liệu giữa các dự án** (VD: không lấy thông số SIM3D, D-ATIS hay AWOS dự án khác điền vào AWOS-04 khi không ghi rõ là tham chiếu).
4. **Văn bản pháp luật phải kiểm tra hiệu lực tại thời điểm chạy** (còn hiệu lực / đã sửa đổi / bị thay thế). Không trích dẫn điều khoản khi chưa đọc được nguyên văn.
5. **Mã thiết bị / part number** chỉ ghi khi có trong tài liệu hãng hoặc hồ sơ nguồn; nếu suy ra thì đánh dấu "suy luận – cần xác minh".
6. Văn phong đầu ra: tiếng Việt, **trang trọng, kỹ thuật, trung tính**; giữ nguyên thuật ngữ tiếng Anh chuyên ngành (AWOS, RVR, ceilometer, present weather sensor, METAR/SPECI, MET REPORT…). Dùng "cáp" thay "dây", "lắp đặt dưới/trong" thay "đi dưới/đi trong".
7. Mỗi phiên chạy kết thúc bằng **nhật ký phiên** (session log): đã làm gì, nguồn nào, lỗi gì, việc còn mở.

---

## 2. KIẾN TRÚC KỸ THUẬT

- **Ngôn ngữ:** Python 3.11+. Quản lý môi trường bằng `uv` hoặc `venv` + `requirements.txt`.
- **LLM:** Anthropic API (Claude) qua SDK `anthropic`; API key đọc từ `.env` (`ANTHROPIC_API_KEY`), **không hard-code**, `.env` nằm trong `.gitignore`. Thiết kế lớp `LLMClient` trừu tượng để sau này có thể đổi model/nhà cung cấp.
- **Điều phối agent:** tự viết orchestrator đơn giản (không bắt buộc framework). Mỗi agent là một class có: `system_prompt` (đọc từ file `prompts/*.md`), danh sách tool, hàm `run(context) -> AgentResult`.
- **Tool use:** dùng tool calling của Claude cho các tool: `read_file`, `search_web`, `fetch_page`, `query_price_db`, `write_excel`, `write_docx`, `write_markdown`.
- **Lưu trữ:** SQLite (`data/kaiwos.db`) cho bảng giá thu thập, nguồn, phản hồi rà soát; thư mục `data/raw/` lưu bản gốc HTML/PDF đã tải (để kiểm chứng lại).
- **Kho tri thức (RAG nhẹ):** chunk + embedding các văn bản pháp luật, BCNCKT, HSMT đã nạp → tìm kiếm ngữ nghĩa khi Agent 2 cần trích dẫn. Có thể dùng `chromadb` hoặc FAISS local. Mỗi chunk giữ metadata: tên văn bản, số hiệu, điều/khoản, trang.
- **Giao diện:** CLI (`typer`) là bắt buộc; thêm giao diện **Streamlit** đơn giản (upload file, chọn agent, xem bảng, tải file kết quả) nếu kịp.
- **Cấu trúc thư mục đề xuất:**

```
KAIwos/
├── CLAUDE.md                 # file prompt này
├── .env.example
├── requirements.txt
├── config/
│   ├── settings.yaml         # khoảng thời gian 3 năm, tỷ giá, nguồn ưu tiên...
│   └── sources.yaml          # danh sách nguồn web + quy tắc truy cập
├── prompts/
│   ├── agent1_gia_hop_dong.md
│   ├── agent2_chien_luoc.md
│   ├── agent3_ban_chao.md
│   └── CHANGELOG.md          # lịch sử chỉnh prompt sau mỗi buổi rà soát
├── src/
│   ├── readers/              # đọc file (mục 3)
│   ├── collectors/           # thu thập web (muasamcong, bidwinner, ...)
│   ├── agents/               # agent1.py, agent2.py, agent3.py, orchestrator.py
│   ├── pricing/              # chuẩn hoá giá, tỷ giá, trượt giá, thống kê
│   ├── legal/                # kho văn bản + kiểm tra hiệu lực
│   ├── writers/              # xuất xlsx/docx/md/pdf (mục 4)
│   ├── review/               # vòng rà soát cuối ngày (mục 7)
│   └── cli.py / app.py
├── input/                    # người dùng thả file vào đây
│   ├── project/              # BCNCKT, bảng kê, HSMT, K0, K1...
│   ├── legal/                # văn bản pháp luật tải về
│   └── manual/               # file tự tải từ site cần đăng nhập
├── output/YYYY-MM-DD/        # kết quả mỗi lần chạy
├── data/                     # kaiwos.db, raw/, vectorstore/
└── tests/
```

---

## 3. ĐỌC FILE ĐẦU VÀO (bắt buộc)

Viết module `src/readers/` với một hàm chung `read_any(path) -> Document` (text + bảng + metadata + số trang), hỗ trợ:

| Định dạng | Thư viện gợi ý | Ghi chú |
|---|---|---|
| PDF có text | `pymupdf` (fitz), `pdfplumber` cho bảng | Giữ số trang để trích dẫn |
| PDF scan | `pytesseract` + `pdf2image` (lang `vie+eng`) | Tự phát hiện trang không có text → OCR; ghi độ tin cậy OCR |
| DOCX | `python-docx` | Đọc cả bảng |
| XLSX/XLS/CSV | `openpyxl`, `pandas` | Đọc mọi sheet, nhận diện dòng tiêu đề, ô gộp |
| MD/TXT | đọc thẳng, UTF-8 | |
| HTML đã lưu | `beautifulsoup4` | |
| ZIP | giải nén vào thư mục tạm riêng rồi đọc từng file | |

Yêu cầu riêng cho dự án AWOS-04 — tự nhận diện và ưu tiên đọc nếu có trong `input/project/`:
- `K0_TOM_TAT_BCNCKT_AWOS04.md` (đọc **đầu tiên**)
- `K1_BCNCKT_AWOS04_fulltext.txt`
- `Bang_ke_khoi_luong_AWOS_04_san_bay_theo_BCNCKT.xlsx` (4 sheet / 4 sân bay)
- File PDF BCNCKT đầy đủ (có phụ lục 1–6)
- `R1_MAU_RA_SOAT_CUOI_NGAY.md` (mẫu rà soát cuối ngày)

Khi đọc bảng kê, phải giữ nguyên cấu trúc hạng mục – đơn vị – khối lượng theo từng sân bay; báo cáo các điểm bất thường phát hiện được (VD: thiếu hạng mục ở 1 sân bay, số lượng khác nhau bất hợp lý giữa các sân bay, ô trống).

---

## 4. XUẤT FILE ĐẦU RA (bắt buộc)

Mỗi lần chạy tạo thư mục `output/YYYY-MM-DD_HHMM_<agent>/` gồm:

**Agent 1:**
- `A1_Bang_gia_tham_chieu_AWOS.xlsx`
  - Sheet `Bang_A_Ket_qua_LCNT`: STT | Tên gói thầu | Dự án | Chủ đầu tư / Bên mời thầu | Sân bay | Số TBMT / KHLCNT | Hình thức LCNT | Phương thức | Giá gói thầu | Giá trúng thầu | Tỷ lệ giảm giá (%) | Nhà thầu trúng | Liên danh (nếu có) | Hãng/xuất xứ thiết bị chính | Số trạm / phạm vi | Ngày phê duyệt KQLCNT | Nguồn (URL/file) | Ngày truy cập | Trích dẫn bằng chứng | Mức tin cậy | Ghi chú
  - Sheet `Bang_B_Don_gia_hang_muc`: đơn giá theo hạng mục thiết bị (cảm biến gió, nhiệt-ẩm, khí áp, mưa, tầm nhìn/RVR, present weather, ceilometer, phần mềm, hiển thị, truyền dẫn, UPS, chống sét, lắp đặt, đào tạo, bảo hành...) – min / trung vị / max / số mẫu / nguồn.
  - Sheet `Bang_C_Cau_truc_gia_de_xuat`: cấu trúc bảng giá dự thầu bám **đúng** bảng kê BCNCKT theo từng sân bay, có cột: hạng mục | đơn vị | khối lượng | đơn giá tham chiếu | khoảng giá hợp lý | đơn giá đề xuất | thành tiền | căn cứ.
  - Sheet `Nguon_khong_truy_cap`, Sheet `Nhat_ky_phien`.
  - Dùng công thức Excel thật (SUM, tỷ lệ) chứ không chỉ dán số; định dạng số VNĐ có phân cách hàng nghìn; cố định dòng tiêu đề; có bộ lọc.
- `A1_Bao_cao_tom_tat.docx` (2–4 trang): phạm vi tìm kiếm, số gói tìm được, mặt bằng giá, xu hướng giảm giá, nhà thầu/hãng chiếm ưu thế, hạn chế dữ liệu.

**Agent 2:**
- `A2_Danh_gia_va_chien_luoc.docx`: (1) tóm tắt gói thầu; (2) căn cứ pháp lý áp dụng kèm tình trạng hiệu lực; (3) checklist tư cách hợp lệ & năng lực (kinh nghiệm, tài chính, hợp đồng tương tự, nhân sự, bảo đảm dự thầu); (4) đánh giá yêu cầu kỹ thuật so với khả năng VTD/liên danh; (5) ma trận rủi ro (khả năng × mức độ, biện pháp); (6) đối thủ tiềm năng; (7) đề xuất chiến lược (độc lập/liên danh/thầu phụ, mức giá mục tiêu, điểm khác biệt kỹ thuật, lịch trình); (8) danh sách việc cần làm + người chịu trách nhiệm (để trống cho lãnh đạo điền).
- `A2_Checklist_tuan_thu.xlsx`: mỗi yêu cầu 1 dòng | căn cứ (văn bản – điều – khoản) | trạng thái Đạt/Chưa đạt/Cần bổ sung | bằng chứng | ghi chú.

**Agent 3:**
- `A3_Ban_chao_da_phuong_an.xlsx` + `.docx`: tối thiểu 3 phương án, mỗi phương án nêu cấu hình thiết bị, tổng giá, chênh lệch so với giá gói thầu, ưu/nhược điểm, rủi ro khi chấm thầu.

**Chung:** mọi file có trang/ô đầu ghi: dự án, ngày tạo, phiên bản prompt đã dùng, **"Tài liệu nội bộ – do AI hỗ trợ soạn, cần người có thẩm quyền rà soát trước khi sử dụng"**. Tuỳ chọn xuất thêm `.md` và `.pdf`.

---

## 5. AGENT 1 — CHI TIẾT

**Nguồn dữ liệu (theo thứ tự ưu tiên, cấu hình trong `sources.yaml`):**
1. Hệ thống mạng đấu thầu quốc gia – muasamcong.mpi.gov.vn (KHLCNT, TBMT, KQLCNT).
2. Bidwinner (bidwinner.info) và các trang tổng hợp đấu thầu (dauthau.asia / dauthau.info…).
3. Website VATM, các công ty quản lý bay khu vực, ACV, các cảng hàng không; báo cáo/tin tức công khai.
4. File người dùng tự nạp vào `input/manual/` (ưu tiên cao vì là bản gốc).

**Quy trình:**
1. Sinh bộ từ khoá: "AWOS", "hệ thống quan trắc khí tượng tự động", "quan trắc khí tượng tự động sân bay", "thiết bị khí tượng hàng không", "RVR", "ceilometer", "đo gió", tên các hãng (Vaisala, All Weather Inc., Campbell, MicroStep-MIS, Lufft, Biral…) + tên cảng hàng không.
2. Tìm & tải → lưu bản gốc vào `data/raw/` → trích xuất trường dữ liệu bằng parser + LLM → ghi DB.
3. **Khử trùng lặp** (cùng số TBMT / cùng gói từ nhiều nguồn) và đối chiếu chéo: nếu 2 nguồn lệch số → giữ cả hai, đánh dấu xung đột.
4. **Chuẩn hoá giá:**
   - Quy về VNĐ; nếu ngoại tệ thì dùng tỷ giá ngày phê duyệt (ghi rõ nguồn tỷ giá).
   - Tách/ước tính VAT, ghi rõ giá trước/sau thuế.
   - Tuỳ chọn quy đổi về thời điểm hiện tại theo chỉ số giá (cấu hình được, mặc định tắt).
   - **Chuẩn hoá theo phạm vi:** giá/trạm, giá/hệ thống, giá/cảm biến — chỉ so sánh các gói có phạm vi tương đương; gói khác phạm vi đánh dấu "không so sánh trực tiếp".
5. Thống kê: min/trung vị/max, tỷ lệ giảm giá trúng thầu so với giá gói, phát hiện ngoại lai (IQR).
6. Dựng **Bảng C** bám bảng kê BCNCKT: map từng hạng mục bảng kê ↔ đơn giá tham chiếu; hạng mục không có tham chiếu thì để trống + ghi "cần báo giá hãng".

**Tiêu chí "tối ưu" cho cấu trúc bảng giá:** đầy đủ hạng mục theo BCNCKT (không thiếu, không thừa), tách rõ thiết bị / lắp đặt / đào tạo / bảo hành / chi phí khác, minh bạch căn cứ từng đơn giá, có khoảng giá để linh hoạt chiến lược, dễ đối chiếu khi bên mời thầu đánh giá.

---

## 6. AGENT 2 — CHI TIẾT

**Kho văn bản (người dùng nạp vào `input/legal/`, agent kiểm tra hiệu lực trước khi dùng):**
- Luật Đấu thầu số 22/2023/QH15, đã sửa đổi bởi Luật số 57/2024/QH15 và Luật số 90/2025/QH15.
- Nghị định 214/2025/NĐ-CP (thay thế Nghị định 24/2024/NĐ-CP từ 04/8/2025) và các nghị định liên quan còn hiệu lực.
- Thông tư 79/2025/TT-BTC và các thông tư hướng dẫn mẫu hồ sơ hiện hành.
- Văn bản ngành hàng không: quy định về bảo đảm khí tượng hàng không của Bộ Xây dựng/Cục HKVN (agent tự tìm và xác minh số hiệu hiện hành), ICAO Annex 3, ICAO Doc 9837 (AWOS tại sân bay), WMO-No. 8.
- Tài liệu dự án: BCNCKT, HSMT (khi có), bảng kê.

> Danh sách trên chỉ là điểm xuất phát; agent **phải tự xác minh** tình trạng hiệu lực và bổ sung văn bản mới nếu có, ghi rõ ngày kiểm tra.

**Quy trình:**
1. Đọc HSMT/BCNCKT → trích các yêu cầu (tư cách, năng lực, kỹ thuật, tiến độ, bảo đảm, phương pháp đánh giá).
2. Đối chiếu từng yêu cầu với văn bản pháp luật (RAG, trích điều/khoản) → phát hiện yêu cầu bất thường/hạn chế cạnh tranh có thể kiến nghị làm rõ.
3. Đối chiếu với hồ sơ năng lực VTD/đối tác liên danh (nếu người dùng nạp) → chỉ ra khoảng trống.
4. Lấy kết quả Agent 1 (mặt bằng giá, đối thủ) → đề xuất chiến lược giá và chiến lược kỹ thuật.
5. Xuất báo cáo + checklist (mục 4).

Agent 2 **chỉ đánh giá và đưa yêu cầu**; mọi kết luận pháp lý ghi là "nhận định tham khảo, cần bộ phận pháp chế/lãnh đạo xác nhận".

---

## 7. VÒNG RÀ SOÁT CUỐI NGÀY & CẢI TIẾN PROMPT

Lưu ý: hệ thống **không "train" mô hình**; chất lượng tăng nhờ (a) dữ liệu tích luỹ trong DB/kho tri thức và (b) chỉnh prompt sau mỗi buổi rà soát. Hãy xây dựng:

1. Lệnh `kaiwos review --date YYYY-MM-DD` sinh file `Ra_soat_cuoi_ngay_YYYY-MM-DD.xlsx` theo mẫu `R1_MAU_RA_SOAT_CUOI_NGAY.md` (nếu có), gồm: từng kết quả agent | đúng/sai/thiếu | nhận xét người rà soát | đề xuất sửa prompt.
2. Lệnh `kaiwos feedback import <file>` nạp nhận xét vào bảng `feedback` trong DB.
3. Lệnh `kaiwos prompt update` đề xuất diff cho file `prompts/*.md` dựa trên feedback → **người dùng duyệt** rồi mới ghi; tăng số phiên bản và ghi `prompts/CHANGELOG.md`.
4. Bộ **regression test**: lưu các câu hỏi/gói thầu mẫu đã được duyệt đúng làm "đáp án chuẩn"; mỗi lần sửa prompt chạy lại để chắc không làm hỏng kết quả cũ.

---

## 8. Ý TƯỞNG BỔ SUNG (làm sau khi xong phần lõi)

- **Hồ sơ đối thủ:** tổng hợp lịch sử trúng thầu theo nhà thầu (số gói, tỷ lệ giảm giá trung bình, hãng thiết bị hay dùng, liên danh hay đi cùng).
- **Theo dõi gói thầu mới:** lệnh `kaiwos watch` quét định kỳ các nguồn công khai, báo khi có KHLCNT/TBMT AWOS mới.
- **So sánh cấu hình kỹ thuật:** bảng map yêu cầu HSMT ↔ model thiết bị các hãng (chỉ ghi model có trong datasheet).
- **Mô phỏng giá thắng thầu:** với giá gói thầu X và mặt bằng giảm giá lịch sử, ước tính xác suất trúng theo mức giá chào (thống kê đơn giản, ghi rõ giả định).
- **Dashboard Streamlit:** biểu đồ giá theo năm/sân bay/hãng, lọc theo chủ đầu tư.
- **Đóng gói:** Dockerfile hoặc PyInstaller để đồng nghiệp chạy không cần cài Python.

---

## 9. GIT & REPO

- Repo: `https://github.com/ducanhlv142/KAIwos` — làm việc trực tiếp trong bản clone của repo này; file này nằm ở gốc repo với tên `CLAUDE.md`.
- Tên package Python: `kaiwos`; lệnh CLI: `kaiwos` (khai báo trong `pyproject.toml` → `[project.scripts]`).
- `.gitignore` **bắt buộc loại trừ**: `.env`, `input/` (trừ `input/**/.gitkeep`), `output/`, `data/` (DB, raw, vectorstore), `__pycache__/`, `.venv/`. Lý do: BCNCKT, bảng kê, HSMT, hồ sơ năng lực và giá là tài liệu nội bộ — **không được đẩy lên GitHub**, kể cả khi repo đang private.
- Chỉ commit: mã nguồn, `prompts/`, `config/*.example.yaml`, test với **dữ liệu mẫu giả lập** (`tests/fixtures/`), tài liệu.
- Branch: `main` luôn chạy được; mỗi bước ở mục 10 làm trên nhánh `feat/<ten-buoc>`, xong + test pass thì merge.
- Commit message ngắn gọn dạng `feat: ...`, `fix: ...`, `docs: ...`, `prompt: ...` (riêng thay đổi prompt agent dùng `prompt:` và ghi phiên bản, VD `prompt: agent1 v0.3 – bổ sung chuẩn hoá giá/trạm`).
- Chỉ commit/push khi tôi yêu cầu hoặc khi kết thúc một bước đã được tôi duyệt.
- Trước mỗi commit chạy `git status` để chắc không có file trong `input/`, `output/`, `data/`, `.env` lọt vào.

---

## 10. KẾ HOẠCH THỰC HIỆN (Claude Code làm theo thứ tự, mỗi bước xong thì chạy test và báo cáo)

1. Clone repo KAIwos, khởi tạo cấu trúc thư mục, `pyproject.toml`, `.gitignore` (mục 9), `requirements.txt`, `.env.example`, `config/*.yaml`.
2. Module `readers` + test với file mẫu (PDF text, PDF scan, DOCX, XLSX nhiều sheet).
3. Module `writers` (xlsx có công thức + định dạng, docx có tiêu đề/bảng/mục lục) + test.
4. DB schema SQLite + lớp truy cập.
5. Agent 1: collector cho nguồn công khai + nạp thủ công; chuẩn hoá giá; xuất A1.
6. Kho văn bản pháp luật + RAG + kiểm tra hiệu lực.
7. Agent 2; xuất A2.
8. Orchestrator + CLI (`kaiwos run agent1|agent2|agent3|all`, `kaiwos review`, `kaiwos feedback`, `kaiwos prompt update`).
9. Agent 3; xuất A3.
10. Streamlit UI (tuỳ chọn), README.md (giới thiệu KAIwos, hướng dẫn cài đặt & sử dụng bằng tiếng Việt).

Trước khi code, hãy **đề xuất kế hoạch chi tiết và hỏi tôi các điểm chưa rõ** (VD: có tài khoản muasamcong không, hồ sơ năng lực VTD ở đâu, có HSMT chưa). Sau mỗi bước, tóm tắt ngắn đã làm gì và bước tiếp theo.
