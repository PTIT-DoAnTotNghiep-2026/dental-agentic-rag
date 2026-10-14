# Hướng dẫn triển khai

Tài liệu này hướng dẫn cài đặt và chạy phần **thu thập và xử lý dữ liệu nha khoa theo 5 nhóm bệnh**
(`data_pipeline/`). Làm lần lượt từ bước 1 đến bước 8 trên một máy mới là có dữ liệu đã chia đoạn của một nhóm bệnh
hoặc cả 5 nhóm.

Mỗi bước có lệnh cho **Windows (PowerShell)** và **Linux / macOS (bash)**. Phần tổng quan dự án xem ở [README.md](README.md),
mô tả chi tiết phần dữ liệu xem ở [data_pipeline/README.md](data_pipeline/README.md).

## 1. Yêu cầu

| Thành phần | Yêu cầu |
|---|---|
| Python | 3.13 (dự án được kiểm thử với Python 3.13.3) |
| Git | bản bất kỳ |
| Mạng | truy cập được msdmanuals.com, medlineplus.gov, nidcr.nih.gov, ebi.ac.uk (Europe PMC), vnras.com, vinmec.com, tapchiyhoctphcm.vn, jmp.huemed-univ.edu.vn |
| Ổ đĩa | vài trăm MB cho dữ liệu crawl của cả 5 nhóm (phần lớn là toàn văn Europe PMC) |

Không cần GPU, không cần tài khoản hay khóa API.

Kiểm tra phiên bản Python:

```powershell
# Windows
py -3.13 --version
```
```bash
# Linux / macOS
python3.13 --version
```

Chưa có Python 3.13: tải ở https://www.python.org/downloads/ (Windows: tích chọn "Add python.exe to PATH" khi cài).

## 2. Lấy mã nguồn

```bash
git clone <địa chỉ repo> dental-agentic-rag
cd dental-agentic-rag/data_pipeline
```

**Mọi lệnh từ đây trở đi chạy trong thư mục `data_pipeline/`.**

## 3. Tạo môi trường ảo và cài thư viện

Môi trường ảo (`.venv`) giữ thư viện của dự án tách khỏi Python của máy.

```powershell
# Windows (PowerShell)
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
```bash
# Linux / macOS
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

- Bật xong, dấu nhắc lệnh có tiền tố `(.venv)`. Mỗi lần mở terminal mới phải chạy lại lệnh bật (`Activate.ps1` hoặc
  `source .venv/bin/activate`).
- Windows báo `running scripts is disabled on this system` khi bật: chạy một lần
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, rồi bật lại.

## 4. Cấu hình `.env`

```powershell
# Windows
copy .env.example .env
```
```bash
# Linux / macOS
cp .env.example .env
```

Mở `.env` và điền:

| Biến | Bắt buộc | Ý nghĩa |
|---|---|---|
| `CONTACT_EMAIL` | có | Email gửi kèm mỗi request của crawler, để quản trị trang nguồn liên hệ khi có sự cố |

`.env` chứa thông tin riêng nên đã nằm trong `.gitignore`, không được commit.

## 5. Kiểm tra cài đặt

```bash
python -m pytest
```

Kết quả đúng: dòng cuối có dạng `154 passed in 1.0s` (số test tăng khi thêm nguồn hoặc câu mẫu `[examples]`), không có
`failed` hay `error`. Bộ test chạy offline, không gọi mạng.

## 6. Chạy thử

Xem 5 nhóm bệnh và các nguồn được bật cho từng nhóm:

```bash
python -m dental_data list
```
```
sau-rang         Sâu răng                        qd3108, msd, nidcr, medlineplus, europepmc, jmphue, tapchiyhoctphcm, vinmec
viem-loi         Viêm lợi                        qd3108, msd, nidcr, medlineplus, europepmc, jmphue, tapchiyhoctphcm, vinmec
viem-quanh-rang  Viêm quanh răng (viêm nha chu)  qd3108, msd, nidcr, medlineplus, europepmc, jmphue, tapchiyhoctphcm, vinmec
e-buot           Ê buốt răng                     qd3108, msd, europepmc, jmphue, tapchiyhoctphcm, vinmec
hoi-mieng        Hôi miệng                       msd, nidcr, medlineplus, europepmc, tapchiyhoctphcm, vinmec
```

Crawl thử một nguồn nhỏ (2 bài MSD của nhóm Hôi miệng, vài giây):

```bash
python -m dental_data crawl msd --topic hoi-mieng
```
```
===== hoi-mieng / msd =====
[plan] hoi-mieng: 2 bài MSD
[1/2] Hơi thở hôi
[2/2] Khô miệng
[done] hoi-mieng: 2 tài liệu -> ...\data_pipeline\data\hoi-mieng\msd.jsonl (+ .csv)
```

Ra đúng như trên là máy đã sẵn sàng crawl.

## 7. Crawl dữ liệu

Một nhóm bệnh, mọi nguồn được bật, có toàn văn bài báo Open Access:

```bash
python -m dental_data crawl all --topic hoi-mieng --fulltext
```

Cả 5 nhóm (thường mất khoảng 30–60 phút, phần lớn là Europe PMC):

```bash
python -m dental_data crawl all --topic all --fulltext
```

Id các nhóm: `sau-rang`, `viem-loi`, `viem-quanh-rang`, `e-buot`, `hoi-mieng`.

Một nguồn cho mọi nhóm, và chuyển dữ liệu của nguồn đó sang máy khác:

```bash
python -m dental_data crawl msd --topic all       # Europe PMC thêm --fulltext
python -m dental_data pack msd                    # -> data/packs/msd.zip
python -m dental_data unpack msd.zip              # trên máy nhận: giải nén vào data/, không ghi đè nguồn khác
```

- **Bị ngắt** (Ctrl+C, mất mạng): chạy lại đúng lệnh cũ. Bài Europe PMC đã có được bỏ qua, trang web đã tải được đọc lại từ
  bộ nhớ đệm `data/raw/`.
- **Một nguồn lỗi** không dừng các nguồn khác. Cuối lần chạy in `[done] lỗi ở: <nhóm>/<nguồn>`; chạy lại riêng nguồn đó, vd.
  `python -m dental_data crawl europepmc --topic hoi-mieng --fulltext`.
- **Lấy thêm bài Europe PMC**: mỗi lần chạy lấy tối đa 300 bài mới cho mỗi truy vấn; chạy lại để lấy tiếp, hoặc thêm
  `--max 0` để lấy hết trong một lần.

### Kết quả

```
data_pipeline/data/
  <nhóm>/<nguồn>.jsonl    tài liệu của một nhóm, mỗi dòng một tài liệu (JSON)
  <nhóm>/<nguồn>.csv      cùng nội dung, mỗi dòng một mục, mở được bằng Excel
  raw/<nguồn>/            HTML / XML / PDF gốc đã tải (bộ nhớ đệm)
```

Định dạng từng trường xem ở [data_pipeline/README.md, mục Định dạng dữ liệu](data_pipeline/README.md#định-dạng-dữ-liệu).

## 8. Xử lý dữ liệu

Làm sạch, lọc bài lạc đề, khử trùng lặp và chia đoạn cho một nhóm, hoặc cả 5 nhóm:

```bash
python -m dental_data process --topic hoi-mieng
python -m dental_data process --topic all
```

Mỗi nhóm được xử lý độc lập: lệnh đọc `data/<nhóm>/<nguồn>.jsonl` và dựng lại toàn bộ `data/<nhóm>/processed/`; nhóm
khác không bị đụng. Crawl thêm xong thì chạy lại lệnh này.

```
data_pipeline/data/<nhóm>/processed/
  chunks.jsonl (+ .csv)   các đoạn văn: dataset fine-tune mô hình embedding của nhóm
  documents.jsonl         tài liệu sau làm sạch, lọc
  rejected.jsonl          tài liệu bị loại kèm lý do
  process_report.json     tham số và số liệu từng bước của lần chạy
```

Muốn đổi tham số xử lý (độ dài đoạn, độ chặt của bộ lọc Europe PMC...) cho riêng một nhóm bệnh: bỏ dấu `#` ở mục `[process]`
cuối file `config/topics/<nhóm>.toml`. Chi tiết: [data_pipeline/README.md, mục Xử lý dữ liệu](data_pipeline/README.md#xử-lý-dữ-liệu-python--m-dental_data-process).

Thống kê và vẽ hình cho báo cáo, sau khi đã `process` các nhóm:

```bash
python -m dental_data stats
```

## Sự cố thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `py` hoặc `python3.13` không tìm thấy | Cài Python 3.13 (bước 1); Windows: cài lại và tích "Add python.exe to PATH" |
| `running scripts is disabled on this system` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` rồi bật lại môi trường ảo |
| `No module named dental_data` | Chưa đứng trong thư mục `data_pipeline/`, hoặc chưa bật môi trường ảo |
| `[lỗi] nhóm không tồn tại: ...` | Sai id nhóm; xem `python -m dental_data list` |
| `không đọc được .../robots.txt - dừng để an toàn` | Kiểm tra mạng (tường lửa, proxy); trang nguồn bị chặn từ mạng hiện tại |
| `[warn] toàn văn PMC...: too many 500 error` | Lỗi tạm thời của máy chủ Europe PMC; bài vẫn được lưu, chỉ thiếu toàn văn |
| Tiếng Việt in ra bị lỗi font (Windows) | Dùng Windows Terminal hoặc PowerShell 7 |

Các thông báo khác: xem [data_pipeline/README.md, mục Xử lý sự cố](data_pipeline/README.md#xử-lý-sự-cố).
