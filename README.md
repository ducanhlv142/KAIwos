# KAIwos

Trợ lý đấu thầu AWOS (hệ thống quan trắc khí tượng tự động tại cảng hàng không) cho phòng dự án VTD, văn phòng Đà Nẵng. Chạy ngay trên máy của bạn. Dự án đầu tiên là AWOS-04 (Đà Nẵng, Liên Khương, Cần Thơ, Vinh); dùng được cho các dự án AWOS khác.

> Mọi kết quả là **tài liệu nội bộ do AI hỗ trợ soạn, cần người có thẩm quyền rà soát trước khi sử dụng**. KAIwos không tự gửi email, không tự gửi yêu cầu báo giá, không tự nộp hồ sơ.

## KAIwos làm được gì

KAIwos đi theo năm bước, bước sau dùng kết quả của bước trước:

| Bước | Việc làm | File chính |
|---|---|---|
| **B1 – Giá và dữ liệu thiết bị** | Gom giá hợp đồng AWOS 3 năm gần nhất; đọc datasheet thiết bị; đối chiếu từng yêu cầu kỹ thuật với thiết bị | `Chi_tiet_gia.xlsx`, `Kho_thiet_bi.xlsx`, `Ma_tran_dap_ung_ky_thuat.xlsx` |
| **B2 – Chiến lược và hãng đối thủ** | Đánh giá gói thầu theo pháp luật và năng lực VTD; so kỹ thuật thiết bị mình chào với các hãng sản xuất khác; cách cạnh tranh hợp pháp | `A2_Danh_gia_va_chien_luoc.docx`, `So_sanh_doi_thu.xlsx`, `Chien_luoc_canh_tranh.docx` |
| **B3 – Bản chào đa phương án** | Ba mức giá chào (tiết kiệm, cân bằng, kỹ thuật cao) bằng công thức Excel | `A3_Ban_chao_da_phuong_an.xlsx` |
| **Phương án hồ sơ** | Lập tối đa 10 phương án (cấu hình, giá, cách cạnh tranh, cách viết hồ sơ), chấm điểm và chọn bằng code | `So_sanh_10_phuong_an.xlsx`, `Ho_so_10_phuong_an.docx`, `Gia_cho_Sales.xlsx` |
| **Tuyên bố đáp ứng** | Điền vào mẫu của dự án cũ, từng dòng yêu cầu của HSMT | `Tuyen_bo_dap_ung_<dự án>_v01.docx` và file truy vết |

Nguyên tắc: **không bịa số liệu**. Mỗi con số có nguồn, trang và trích dẫn nguyên văn. Phép tính, đổi đơn vị, so ngưỡng, xếp hạng do chương trình làm; AI chỉ đọc tài liệu và viết lời nhận xét. Thiếu dữ liệu thì để trống và ghi rõ còn thiếu gì, không điền đại.

## Dự án này tốn nhiều token

KAIwos phải đọc tài liệu dài (BCNCKT, HSMT, datasheet) và có bước tìm nhiều vòng, nên **mỗi lần chạy dùng nhiều token**. Con số dưới đây đo thật từ cơ sở dữ liệu của dự án AWOS-04 (tính cả đọc và ghi bộ nhớ đệm):

| Bước | Số lượt gọi Claude | Token | Ghi chú |
|---|---|---|---|
| Đọc BCNCKT, trích yêu cầu (`match read`) | 27 | khoảng 438.000 | Tốn nhất; 450 yêu cầu từ một bản BCNCKT dài |
| Bóc lại đơn giá cũ (`price reextract`) | 7 | khoảng 156.000 | Chạy lại khi đổi prompt |
| Đọc datasheet, manual của mình (22 tài liệu) | 60 | khoảng 765.000 | Mỗi tài liệu đọc một lần; manual dài tốn hơn datasheet nhiều |
| Tìm và đọc một datasheet hãng đối thủ | 3 | khoảng 42.000 | Datasheet 3 trang, tính cả lượt tìm trên mạng |
| Tìm giá công khai của một hãng | 2 | khoảng 38.000 | Thường không có giá, vẫn tốn lượt tìm |
| Đọc ngưỡng tiêu chuẩn của một loại cảm biến | 1 | khoảng 11.000 | 18 điều khoản về gió; lưu lại, lần sau không tốn |
| Phân tích cách cạnh tranh | 1 | khoảng 12.000 | Khi mới có một loại cảm biến so được |

Bảng so hãng, bảng giá và các file Excel do chương trình tính, không tốn token.

Chưa đo được (chưa chạy thật): viết phần "cách viết hồ sơ" của 10 phương án (10 lượt gọi). Số token của từng lần chạy được in cuối lệnh, và giao diện có ô **Token đã dùng** của cả dự án.

**Cách giảm:**
- Đọc mỗi tài liệu **một lần**. Hệ thống nhớ đoạn đã đọc; chỉ dùng `--again` khi thật sự đổi prompt.
- Chỉ nạp datasheet của thiết bị định chào, không nạp cả thư mục.
- Chạy `kaiwos plans run --no-llm` khi chỉ cần điểm và giá (bỏ 10 lượt gọi viết lời).
- Các lệnh xuất file (`... report`) không gọi Claude, chạy bao nhiêu lần cũng không tốn token.
- Giới hạn mỗi lượt bằng `--max-chunks` rồi chạy lại để đọc tiếp.

**Khi hết hạn mức hoặc bị ngắt giữa chừng:** chạy lại đúng lệnh cũ. Các bước đọc tài liệu và lập phương án nhớ chỗ đã làm, chỉ làm tiếp phần còn lại và in ra "mới đọc tới đâu". Nếu thấy lỗi `401` hay "token hết hạn", mở cửa sổ lệnh, gõ `claude`, rồi `/login`.

## Cài đặt trên Windows

Làm lần lượt từng lệnh trong PowerShell. Cần cài sẵn: **Python 3.13** (3.11 đến 3.13 đều được, 3.14 chưa hỗ trợ), **Git**, **uv** ([hướng dẫn](https://docs.astral.sh/uv/)) và **Claude Code** đã đăng nhập (mở `claude` được trong cửa sổ lệnh).

```powershell
git clone https://github.com/ducanhlv142/KAIwos
```

```powershell
cd KAIwos
```

```powershell
uv venv --python 3.13
```

```powershell
uv pip install -e ".[dev,ui]"
```

```powershell
copy config\settings.example.yaml config\settings.yaml
```

```powershell
copy config\sources.example.yaml config\sources.yaml
```

```powershell
copy .env.example .env
```

Kiểm tra cài đặt:

```powershell
.\.venv\Scripts\python -m pytest -q
```

Cách dùng Claude được chọn trong `config\settings.yaml`, mục `llm.backend`: `claude_cli` (mặc định, dùng Claude Code đã đăng nhập, không cần API key) hoặc `anthropic_api` (điền `ANTHROPIC_API_KEY` trong `.env`). Đọc PDF scan cần thêm Tesseract OCR có gói ngôn ngữ `vie`.

Lần đầu dùng kho văn bản pháp luật hoặc kho thiết bị, mô hình tìm kiếm đa ngôn ngữ được tải về máy.

## Chuẩn bị file: bỏ gì vào đâu

| Thư mục | Bỏ vào | Dùng cho |
|---|---|---|
| `input/project/` | BCNCKT (nên là PDF để có số trang), bảng kê khối lượng `bang_ke.xlsx` (không bắt buộc), HSMT khi có, file giá vốn `gia_von.xlsx` | Mọi bước |
| `input/company/` | Hồ sơ năng lực VTD, đối tác liên danh | B2 |
| `input/manual/` | File tự tải từ trang cần đăng nhập (kết quả lựa chọn nhà thầu, thông báo mời thầu, hợp đồng) | B1 |
| `input/equipment/` | Datasheet, manual thiết bị định chào | B1 |
| `input/standards/` | Tiêu chuẩn ICAO, WMO, ISO bạn có quyền dùng | B1 |
| `input/competitors/` | Tài liệu có giá của nhà thầu khác (không bắt buộc) | B2 |
| `input/legal/` | Luật, nghị định, thông tư đã tải | B2 |
| `input/templates/` | **Một** file `.docx` tuyên bố đáp ứng của dự án tương tự | Tuyên bố đáp ứng |

**Đối thủ là hãng sản xuất thiết bị.** Hệ thống không gán sẵn hãng nào là của mình: mỗi gói bạn tự chọn hãng để chào, các hãng còn lại là đối thủ. Gói này chào AWI thì so với Vaisala, gói khác chào Vaisala thì AWI thành đối thủ. Vào tab Thiết bị & tiêu chuẩn, mục **Đối thủ**:
1. Chọn **Hãng mình chào**, **Loại thiết bị**, **Model mình chào** và các **Hãng đối thủ** (đã chọn sẵn theo loại thiết bị, gõ thêm được).
2. Bấm **Tìm datasheet hãng đối thủ**: hệ thống tìm tài liệu công khai, đọc một lần rồi lưu vào kho. Hãng đã có datasheet thì không tìm lại.
3. Xem bảng so: theo yêu cầu dự án, theo tiêu chuẩn đã nạp, và so thẳng thông số. Mỗi số có trang nguồn; thiếu số liệu thì ghi "Chưa rõ".
4. Đổi **Hãng mình chào** lúc nào cũng được, bảng so tự đảo theo, không tốn token. Phần **Cách cạnh tranh** viết riêng cho từng hãng nên phải bấm phân tích lại.
5. Bấm **Tìm giá công khai** nếu cần; không có giá thì để trống. Bấm **Lập file So_sanh_doi_thu.xlsx** để xuất.

Đã chọn hãng để chào thì phương án hồ sơ chỉ lấy thiết bị của hãng đó; loại nào kho chưa có datasheet của hãng thì lấy hãng khác và có dòng cảnh báo. Danh sách hãng nằm ở `config/hang_san_xuat.yaml`, sửa được. **Nhà thầu** chỉ so về giá, xem mục Nhà thầu.

**File tổng hợp dùng chung mọi dự án** (tab Thiết bị & tiêu chuẩn, lưu ở `output/_kho/tong_hop/`):
- `Danh_muc_cam_bien.xlsx`: mỗi hãng, model một dòng với các thông số chính. Không tốn token.
- `Gia_nha_thau.xlsx`: nhà thầu, các gói đã trúng, giá trúng, mức giảm giá. Không tốn token.

**Giá vốn `gia_von.xlsx`** nhận một trong hai dạng:
- **Bảng tính chi phí và lãi** của công ty (có sheet `Cal` và `P&L`): hệ thống lấy tỷ giá, phí, hệ số, tỷ lệ chi phí từ chính file đó, ghép theo **Ký mã hiệu**, và xuất `Gia_cho_Sales.xlsx` gồm hai sheet `Cal`, `P&L` có công thức sống. Khoản riêng từng hợp đồng (thuê lắp đặt, bảo lãnh dự thầu) để trống cho bạn nhập.
- Bảng đơn giản có cột **Giá vốn** và cột **Hạng mục** (hoặc **Hãng** cùng **Model**).

Thiếu file này, hệ thống chỉ ra tổng tạm tính và không tính lợi nhuận.

**Tab "Bảng tính lãi" trên web:** nạp file BTL mẫu một lần, sửa giá mua, hệ số, chi phí là thấy ngay giá chào, lãi và giá hoà vốn. Bấm **Lưu và lập file Excel** để có file đúng định dạng mẫu (`output/<dự án>/B3_gia/BTL_<dự án>_<ngày>.xlsx`). Hạng mục và số riêng của hợp đồng mẫu không tự chép sang dự án mới. Phần đánh giá rủi ro bên phải sheet P&L giữ nguyên như mẫu, cần rà lại.

Các thư mục `input/`, `output/` và file `.env` **không bao giờ được đưa lên Git**.

## Chạy từng bước

### Cách dễ nhất: giao diện web

Bấm đúp file **`chay_kaiwos.bat`** trong thư mục KAIwos. Hoặc gõ lệnh:

```powershell
.\.venv\Scripts\streamlit run src\kaiwos\app.py
```

Trình duyệt mở trang KAIwos. Nhập tên dự án (và giá gói thầu nếu đã có) ở thanh bên. Hàng chỉ số phía trên cho biết: đang làm theo **BCNCKT** (phân tích sơ bộ) hay **HSMT**, **baseline** hiện tại, và số **token** đã dùng. Tab **Luồng làm việc** đi lần lượt năm bước từ trên xuống; mỗi bước có nút chạy riêng, trạng thái, file tải về và mục **Còn chưa rõ**. Các tab còn lại để nạp file, xem dữ liệu giá, kho thiết bị và các lượt kết quả cũ.

### Dòng lệnh

Chạy theo thứ tự; lệnh nào cũng có thể chạy lại.

```powershell
kaiwos run agent1 --boq input\project\bang_ke.xlsx          # B1: giá hợp đồng và bảng giá
kaiwos equipment ingest                                       # đọc datasheet trong input\equipment
kaiwos match read input\project\BCNCKT.pdf                    # trích yêu cầu kỹ thuật, lập ma trận
kaiwos run agent2 --boq input\project\bang_ke.xlsx           # B2: đánh giá và chiến lược
kaiwos compete datasheets --hang Vaisala --device "cảm biến gió"   # tìm và đọc datasheet hãng đối thủ
kaiwos compete compare --hang "<hãng mình chào>"              # so kỹ thuật với hãng đối thủ (không tốn token)
kaiwos compete run                                            # B2: cách cạnh tranh
kaiwos run agent3 --boq input\project\bang_ke.xlsx           # B3: ba mức giá chào
kaiwos plans run                                              # lập và so các phương án hồ sơ
kaiwos plans approve PA01                                     # bạn duyệt một phương án
kaiwos statement make                                         # Tuyên bố đáp ứng
```

(Trong PowerShell, gõ `.\.venv\Scripts\kaiwos` thay cho `kaiwos` nếu chưa kích hoạt môi trường bằng `.\.venv\Scripts\Activate.ps1`.)

Khi có HSMT chính thức:

```powershell
kaiwos match read input\project\HSMT.pdf --hsmt     # đọc HSMT
kaiwos match confirm HSMT.pdf                       # bạn xác nhận đây là HSMT chính thức
kaiwos plans run --fresh                            # lập lại phương án theo HSMT
```

HSMT tách nhiều file (ví dụ Chương III, Chương V) thì đọc và xác nhận **từng file**; hệ thống gộp lại. Đọc nhầm file vào dự án thì gỡ bằng `kaiwos match remove "tên file" --project <dự án>` hoặc nút **Gỡ file** trong mục Đối chiếu.

Từ lúc xác nhận, mọi file bỏ nhãn "Phân tích sơ bộ theo BCNCKT". Khi đã có HSMT, **phương pháp chấm điểm phải khai đúng theo HSMT** (kèm trang) trong mục `plans.evaluation` của `config\settings.yaml`; chưa khai thì hệ thống không chấm và ghi "chưa chấm".

## Đọc từng file kết quả

Kết quả của dự án nằm ở `output\<dự án>\`.

| File | Đọc thế nào |
|---|---|
| `B1_du_lieu\Chi_tiet_gia.xlsx` | Từng mức giá với trạng thái "Dùng được / Tham khảo / Mâu thuẫn". Cột "Còn thiếu" nói cần hỏi gì thêm. Chỉ giá "Dùng được" mới vào phép tính |
| `B1_du_lieu\Ma_tran_dap_ung_ky_thuat.xlsx` | Mỗi yêu cầu kỹ thuật so với từng model: Đạt, Không đạt, Có điều kiện, Chưa rõ. "Đạt" luôn kèm trang datasheet. Sheet `Con_chua_ro` là việc cần làm tiếp |
| `B1_du_lieu\Kho_thiet_bi.xlsx`, `Kho_tieu_chuan.xlsx` | Thông số đã đọc từ datasheet và tiêu chuẩn, kèm file và số trang |
| `B2_chien_luoc\Chien_luoc_canh_tranh.docx` | Các đòn cạnh tranh theo nhóm, mỗi đòn có căn cứ, lợi ích, rủi ro, bằng chứng cần nộp. Đòn không có căn cứ ghi "Không dùng được" |
| `Phuong_an_ho_so\So_sanh_10_phuong_an.xlsx` | Điểm từng phương án, nhật ký so từng cặp, độ nhạy khi đổi trọng số, xếp hạng chỉ theo giá |
| `Phuong_an_ho_so\Ho_so_10_phuong_an.docx` | Trang đầu là phương án nên chọn và lý do; sau đó mỗi phương án đủ cấu hình, giá, cách cạnh tranh, cách viết hồ sơ |
| `B3_gia\Gia_cho_Sales.xlsx` | **Nội bộ.** Giá vốn, giá chào, giá sàn thương lượng, mục nào cắt được |
| `B3_gia\Yeu_cau_bao_gia_NSX_..._NHAP.docx` | Bản nháp gửi nhà sản xuất, mỗi hãng một file; không có giá vốn, lợi nhuận hay hãng khác. Bạn đọc lại rồi tự gửi |
| `B3_gia\Bao_cao_phuong_an_gia.docx` | Phương án rẻ nhất mà vẫn hợp lệ, chênh bao nhiêu so với baseline, báo giá nào cần xin trước |
| `Tuyen_bo_dap_ung\Tuyen_bo_dap_ung_<dự án>_vNN.docx` | Mỗi lần chạy ra số phiên bản mới, không ghi đè. `_NHAP` trong tên là còn thiếu. Chỗ tô vàng **[CẦN BỔ SUNG: …]** là việc bạn phải điền |
| `Tuyen_bo_dap_ung\..._truy_vet.xlsx` | Từng dòng: yêu cầu nguyên văn, model, trang datasheet, kết quả đối chiếu; sheet riêng cho dòng không đáp ứng |

Mỗi file đều mở đầu bằng phần kết luận ngắn. Trước khi dùng, hãy xem sheet hoặc mục "Còn chưa rõ".

**Không có bảng kê khối lượng.** Vẫn chạy được: mỗi loại thiết bị trong yêu cầu tính 1 bộ, nên tổng giá chỉ để so các phương án với nhau, không dùng làm giá chào. Tuyên bố đáp ứng không cần số lượng. Agent 3 (B3) vẫn cần bảng kê.

**Phương án "tạm tính".** Khi kho thiết bị hoặc kho giá còn mỏng, mọi phương án đều thiếu dữ liệu. KAIwos vẫn đưa ra "baseline tạm" và liệt kê báo giá cần xin trước; baseline tạm **chưa phải kết luận**.

## Dữ liệu lưu ở đâu

| Thư mục | Nội dung |
|---|---|
| `output\_he_thong\kaiwos.db` | Cơ sở dữ liệu chính |
| `output\_he_thong\raw\` | Bản gốc các trang web đã tải |
| `output\_he_thong\vectorstore\` | Kho tìm kiếm văn bản pháp luật |
| `output\_he_thong\sao_luu\` | Bản sao lưu tự động trước mỗi lần nâng cấp cơ sở dữ liệu |
| `output\_kho\` | Kho thiết bị (có cả hãng đối thủ), tiêu chuẩn, file tổng hợp dùng chung các dự án |
| `output\<dự án>\` | File kết quả của từng dự án |

**Sao lưu và chuyển máy:** đóng KAIwos, chép cả hai thư mục `input\` và `output\` sang máy mới, rồi cài đặt như trên và chép đè vào. Khi cấu trúc dữ liệu đổi, KAIwos tự sao lưu rồi mới nâng cấp.

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `HTTP 401`, "token hết hạn" | Gõ `claude`, rồi `/login`; chạy lại lệnh cũ, hệ thống làm tiếp chỗ dở |
| Lệnh báo thiếu HSMT, phương án được duyệt hoặc file mẫu | Làm đúng việc được nêu rồi chạy lại; mỗi thứ thiếu được liệt kê riêng |
| "Chưa chắc cột của mẫu" khi lập Tuyên bố đáp ứng | Xem danh sách cột lệnh in ra, xác nhận bằng `--cot "1=stt,2=yeu_cau,3=chao,4=model,5=ket_qua"` |
| Ma trận toàn "Chưa rõ" | Kho thiết bị chưa có datasheet: nạp bằng `kaiwos equipment ingest` |
| Mọi phương án đều "tạm tính" | Thiếu giá hoặc yêu cầu còn chưa rõ: xem mục "Còn chưa rõ" của bước Phương án hồ sơ |
| Trang web báo cần đăng nhập, captcha, lỗi 403 | KAIwos không vượt qua. Tự tải file về, bỏ vào `input\manual\` |
| Trình duyệt hỏi nơi lưu hàng loạt file | Chỉ tải khi bấm nút; nếu trình quản lý tải (IDM) vẫn hỏi, tắt chức năng bắt tải trên trang này |
| Python 3.14 không cài được | Dùng Python 3.13 (`uv venv --python 3.13`) |

## Những gì đã thử trên dữ liệu thật

| Phần | Tình trạng |
|---|---|
| Giá hợp đồng, bảng giá, tỷ giá | Đã chạy thật. Kho giá còn mỏng: hơn 20 mức giá, chưa mức nào đủ điều kiện dùng trong phép tính |
| Đọc BCNCKT AWOS-04 | Đã chạy thật (450 yêu cầu); khoảng một phần ba trích dẫn chưa khớp nguyên văn |
| Đối chiếu yêu cầu với thiết bị | Đã chạy với 22/43 tài liệu thiết bị. Tách từng ý của yêu cầu về cảm biến: 11 đạt, 7 có điều kiện, 115 chưa rõ (chủ yếu vì chưa đọc hết datasheet) |
| So với hãng đối thủ, cách cạnh tranh | Đã chạy thật với cảm biến gió: AWI và Vaisala, cả hai chiều. Các hãng và loại cảm biến khác chưa tìm datasheet |
| Phương án hồ sơ và giá | Đã chạy trên bảng kê thật nhưng chỉ ra 1 phương án chưa kết luận (thiếu datasheet, giá vốn) |
| Tuyên bố đáp ứng | Mới thử bằng mẫu giả lập (đã mở bằng Word xem bố cục); chưa có HSMT và mẫu thật |

## Giới hạn hiện tại

- Danh sách yêu cầu do AI trích từ tài liệu: có thể sót hoặc trích sai chỗ. Đối chiếu số dòng với HSMT trước khi nộp.
- PDF scan được OCR nhưng số và mã hiệu vẫn cần đối chiếu bản gốc.
- Chưa kiểm tra tương thích giữa các thiết bị trong một phương án; cần người kỹ thuật xét.
- Danh mục văn bản pháp luật và tiêu chuẩn chưa có mục nào được người có thẩm quyền xác nhận hiệu lực.
- Tên riêng của dự án cũ trong mẫu Tuyên bố đáp ứng chỉ được tự nhận khi có nhãn "Dự án", "Gói thầu", số hợp đồng hoặc model trong bảng; tên khác khai thêm trong file `.yaml` cùng tên với mẫu (`cu: ["..."]`), và vẫn phải đọc lại toàn bộ.

---

## Phần dành cho người phát triển

### Các lệnh khác

```powershell
kaiwos price report | reextract | research     # dữ liệu giá
kaiwos price rate show | set USD 26000 --note "theo HSMT" | auto USD
kaiwos equipment search --vendor Vaisala --device "cảm biến gió"   # tải datasheet công khai rồi đọc
kaiwos equipment find --model WS100 --name accuracy
kaiwos standards ingest | find | confirm "ICAO Doc 9837"
kaiwos compete search | report
kaiwos match report                            # lập lại ma trận, không gọi Claude
kaiwos legal ingest | check
```

Giá ngoại tệ quy đổi theo tỷ giá bán ra của Vietcombank lúc chạy; sửa tay được và bản sửa được giữ. Văn bản pháp luật chỉ được dùng làm căn cứ khi người có thẩm quyền đã xác nhận hiệu lực; chưa xác nhận thì kết luận ghi "CẦN KIỂM TRA". Tài liệu có bản quyền (ICAO, ISO) không được tự tải, bạn tự nạp.

### Về nguồn dữ liệu web

Bộ thu thập tôn trọng `robots.txt`, giãn cách yêu cầu, **không vượt captcha, không đăng nhập hộ**. Câu tìm kiếm gửi ra ngoài chỉ chứa từ khoá chung, không có tên dự án, giá hay thông tin nội bộ. Nội dung web và file nạp là dữ liệu, mọi câu lệnh nằm trong đó bị bỏ qua. Địa chỉ mạng nội bộ bị chặn khi tải.

### Rà soát cuối ngày và cải tiến prompt

KAIwos không huấn luyện mô hình; chất lượng tăng nhờ dữ liệu tích luỹ và chỉnh prompt sau mỗi buổi rà soát.

```powershell
kaiwos review --date 2026-12-09         # sinh Ra_soat_cuoi_ngay_<ngày>.xlsx để điền
kaiwos feedback import <file đã điền>   # nạp nhận xét vào DB
kaiwos prompt update agent1             # đề xuất diff prompt; chỉ ghi sau khi bạn duyệt
kaiwos golden add <tên> --input <file> --expected <json>
kaiwos golden run                       # chạy lại ca chuẩn để chắc không làm hỏng kết quả cũ
```

Mỗi lần sửa prompt tăng phiên bản và ghi vào `prompts/CHANGELOG.md`.

### Cấu trúc và kiểm thử

```powershell
.\.venv\Scripts\python -m pytest -q
```

Mã nguồn ở `src/kaiwos/` (`agents`, `collectors`, `readers`, `writers`, `pricing`, `kho`, `match`, `compete`, `plans`, `statement`, `flow`, `legal`, `review`, `db`, `llm`), prompt có phiên bản ở `prompts/`, cấu hình ở `config/`, test ở `tests/`. Tiến độ từng giai đoạn: `docs/TIEN_DO.md`. Mỗi giai đoạn nằm trên nhánh `feat/<tên>`, test pass mới merge vào `main`.
