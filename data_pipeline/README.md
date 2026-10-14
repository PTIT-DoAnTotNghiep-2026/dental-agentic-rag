# Data pipeline: thu thập và xử lý dữ liệu nha khoa

Phần đầu tiên của hệ thống [dental-agentic-rag](../README.md). Dữ liệu dùng cho Tool 1 (tri thức nội bộ, fine-tune embedding)
(sơ đồ: [../docs/agentic_rag_architecture.png](../docs/agentic_rag_architecture.png)).

**Phạm vi: 5 nhóm chủ đề**

| id | Nhóm | Tiếng Anh |
|---|---|---|
| `sau-rang` | Sâu răng | Dental caries |
| `viem-loi` | Viêm lợi | Gingivitis |
| `viem-quanh-rang` | Viêm quanh răng (viêm nha chu) | Periodontitis |
| `e-buot` | Ê buốt răng | Dentin hypersensitivity |
| `hoi-mieng` | Hôi miệng | Halitosis |

Mỗi nhóm có một file cấu hình `config/topics/<id>.toml` và một thư mục dữ liệu `data/<id>/`, dùng để fine-tune mô hình
embedding riêng của nhóm. Mỗi nguồn dữ liệu có một crawler `dental_data/sources/<nguồn>.py` và một file cấu hình
`config/sources/<nguồn>.toml` (nhóm nào lấy bài / truy vấn nào ở nguồn đó). Một bài thuộc nhiều nhóm có mặt ở thư mục của
từng nhóm.

## Cài đặt
Hướng dẫn từng bước cho Windows và Linux / macOS: [../GETTING_STARTED.md](../GETTING_STARTED.md). Tóm tắt (Windows):
```powershell
cd data_pipeline                          # mọi lệnh bên dưới chạy trong thư mục này
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1              # bật môi trường ảo (mỗi lần mở terminal mới)
pip install -r requirements.txt
copy .env.example .env
```
Điền vào `.env`:
- `CONTACT_EMAIL`: bắt buộc. Email được gửi trong User-Agent để quản trị trang liên hệ được khi có sự cố.

Mọi lệnh bên dưới chạy tại thư mục `data_pipeline/`, với môi trường ảo đã bật.

## Quy trình đầy đủ

### Bước 1: Crawl
Mỗi nguồn được crawl cho mọi nhóm (`--topic all`) hoặc một nhóm (`--topic <nhóm>`, với `<nhóm>` là `sau-rang`, `viem-loi`,
`viem-quanh-rang`, `e-buot`, `hoi-mieng`).
```powershell
python -m dental_data list                                     # nhóm -> nguồn dùng cho nhóm; nguồn -> nhóm dùng nguồn
python -m dental_data crawl qd3108 --topic all                 # các bệnh khai báo trong QĐ 3108
python -m dental_data crawl msd --topic all                    # bài MSD (nghỉ 2,5 giây giữa các bài)
python -m dental_data crawl nidcr --topic all                  # trang NIDCR
python -m dental_data crawl medlineplus --topic all            # chủ đề MedlinePlus
python -m dental_data crawl vinmec --topic all                 # bài viết + trang bệnh Vinmec 
python -m dental_data crawl tapchiyhoctphcm --topic all        # tóm tắt bài Tạp chí Y học TP.HCM khớp tiêu đề
python -m dental_data crawl jmphue --topic all --ignore-missing-robots   # Tạp chí Y Dược học Huế: tóm tắt + toàn văn PDF
python -m dental_data crawl europepmc --topic hoi-mieng --max 5 --recent 2   # (tùy chọn) chạy thử, 5 + 2 bài mỗi truy vấn
python -m dental_data crawl europepmc --topic all                 # 300 bài trích dẫn nhiều + 50 bài mới nhất mỗi truy vấn
python -m dental_data crawl europepmc --topic e-buot --max 0      # lấy hết cho nhóm ít bài
```
Mọi nguồn cho một nhóm: `python -m dental_data crawl all --topic <nhóm> --fulltext`; nguồn nào lỗi thì in ra và chạy tiếp.
- Kết quả ghi vào `data/<nhóm>/<nguồn>.jsonl` (+ `.csv`).
- Dòng `[warn] ... kiểm tra config/sources/<nguồn>.toml [<nhóm>]` nghĩa là bài khai báo trong cấu hình không tìm thấy ở
  nguồn.
- `[lỗi] nhóm ... chưa dùng nguồn ...`: `config/sources/<nguồn>.toml` chưa có mục của nhóm đó (xem `list`).
- Bị ngắt (Ctrl+C, mất mạng) thì chạy lại **đúng lệnh cũ**, bài Europe PMC đã có được bỏ qua. Muốn thêm bài Europe PMC thì
  chạy lại: mỗi lần lấy thêm tối đa 300 bài kế tiếp cho mỗi truy vấn (xem
  [Europe PMC: chạy lại](#europe-pmc-chạy-lại-và-dựng-lại)).
- Chuyển dữ liệu của một nguồn sang máy khác: `python -m dental_data pack <nguồn>` tạo `data/packs/<nguồn>.zip` chứa
  `<nhóm>/<nguồn>.jsonl` (+ `.csv`) của mọi nhóm (`--with-raw` kèm `raw/<nguồn>/`); trên máy nhận,
  `python -m dental_data unpack <nguồn>.zip` giải nén vào `data/`. Tên file của mỗi nguồn khác nhau, nên gói của các
  nguồn khác nhau giải nén chồng lên nhau không ghi đè nhau.

### Bước 2: Xử lý một nhóm bệnh → `data/<nhóm>/processed/`
Chạy sau khi đã có dữ liệu crawl của các nguồn.
```powershell
python -m dental_data process --topic <nhóm>          # all = lần lượt mọi nhóm
python -m dental_data stats                           # (tùy chọn) thống kê + hình cho báo cáo, sau khi process
```
- Lệnh in bảng thống kê theo nguồn và theo nhãn nhóm.
- Mở `data/<nhóm>/processed/chunks.csv` (Excel) để đọc các đoạn văn, và `rejected.jsonl` để xem bài bị loại cùng lý do.
- Muốn đổi tham số (độ dài đoạn, độ chặt bộ lọc...) cho riêng một nhóm: mục `[process]` trong file cấu hình nhóm, xem
  [Xử lý dữ liệu](#xử-lý-dữ-liệu-python--m-dental_data-process).

### Kiểm tra
```powershell
python -m pytest                                      # chạy sau mỗi lần sửa config/ hoặc code
```

## Cấu trúc thư mục
```
config/
  topics/<nhóm>.toml        mỗi nhóm một file: từ khóa, câu mẫu kiểm tra từ khóa [examples], tham số xử lý
                            [process]
  sources/<nguồn>.toml      mỗi nguồn một file: mỗi nhóm một mục [<nhóm>] gồm bài / truy vấn và tùy chọn
dental_data/                package Python, chạy bằng: python -m dental_data ...
  cli.py                    dòng lệnh list / crawl / pack / unpack / process / stats
  pack.py                   đóng gói / giải nén dữ liệu của một nguồn để trao đổi
  settings.py  topics.py    đường dẫn, .env, phiên bản mã nguồn (commit); đọc config/topics/ + config/sources/, khớp từ khóa
  http.py  text.py  storage.py  schema.py   tải trang, làm sạch văn bản, đọc/ghi JSONL, schema tài liệu
  sources/                  mỗi nguồn một module (hoặc một thư mục: europepmc/, vinmec/, tapchiyhoctphcm/, jmphue/), tự
                            được nhận: qd3108, msd, nidcr, medlineplus, europepmc, vinmec, tapchiyhoctphcm, jmphue
    __init__.py             tìm nguồn, các khai báo bắt buộc / tùy chọn của một module nguồn
    base.py                 phần dùng chung: WebFetcher (robots.txt, giãn cách, cache), config_option, save_docs
    _template.py            file mẫu cho nguồn mới (không được chạy)
  pipeline/
    process/                xử lý dữ liệu một nhóm, mỗi bước một file:
      clean.py              chuẩn hóa, gọi clean_text của nguồn, bỏ mục tham khảo
      filtering.py          gắn nhãn nhóm, loại bài Europe PMC lạc đề
      dedup.py              khử trùng lặp tài liệu và đoạn
      chunk.py              chia đoạn, chọn đoạn bài toàn văn
      runner.py             ghép các bước, tham số mặc định (DEFAULTS), báo cáo
    stats.py                thống kê mô tả + vẽ hình
tests/                      pytest, chạy offline; tests/sources/test_template.py là test mẫu cho nguồn mới
  fixtures/                 bản chụp cấu hình (topics/, sources/) cho test phần dùng chung; không sửa khi đổi cấu hình thật
data/                       (không có trong git, tạo ra khi chạy)
  <nhóm>/<nguồn>.jsonl      tài liệu đã crawl của một nhóm (+ .csv)
  <nhóm>/processed/         đầu ra của process cho nhóm đó: chunks.jsonl là dataset fine-tune của nhóm
  raw/<nguồn>/              HTML / XML / PDF gốc (cache dùng chung), để sửa parser hoặc dựng lại mà không phải tải lại
  corpus_stats.json         đầu ra của stats
```

## Cấu hình nhóm: `config/topics/<id>.toml`

File của nhóm chỉ chứa phần áp dụng cho mọi nguồn: tên, từ khóa, câu mẫu kiểm tra, tham số xử lý. Bài / truy vấn của
nhóm ở từng nguồn nằm ở [Cấu hình nguồn](#cấu-hình-nguồn-configsourcesnguồntoml). Ví dụ `config/topics/hoi-mieng.toml`
(rút gọn):

```toml
id = "hoi-mieng"                    # phải trùng tên file
order = 5                           # thứ tự nhóm khi liệt kê / báo cáo
name = "Hôi miệng"
name_en = "Halitosis"
keywords_vi = ['hôi miệng', 'hơi thở (hôi|có mùi)', ...]     # regex, không phân biệt hoa thường, có ranh giới từ
keywords_en = ['halitosis', 'bad breath', 'oral malodou?r', ...]

[examples]                          # câu mẫu kiểm tra từ khóa, chạy bằng python -m pytest
match = ["Hơi thở hôi buổi sáng", "Halitosis and tongue coating", ...]
no_match = []
```

Các khóa cấp gốc (`id` ... `keywords_en`) phải đứng **trước** mục `[...]` đầu tiên. Mục được phép:

| Mục | Khóa | Giá trị |
|---|---|---|
| `[examples]` | `match`, `no_match` | câu phải khớp / không được khớp từ khóa của nhóm |
| `[process]` | xem [Xử lý dữ liệu](#xử-lý-dữ-liệu-python--m-dental_data-process) | (tùy chọn) tham số xử lý riêng của nhóm |

Mục nguồn (vd. `[msd]`) trong file nhóm bị báo lỗi: cấu hình nguồn chỉ nằm ở `config/sources/`.

**Từ khóa** (`keywords_vi`, `keywords_en`):
- Dùng ở bước `process` để:
  - gắn nhãn tài liệu và đoạn văn;
  - lọc bài Europe PMC lạc đề.
- Viết trong nháy đơn `'...'` (chuỗi literal của TOML) để không phải escape dấu `\`.
- **Phải đủ cụ thể.** "nhạy cảm" đơn lẻ khớp cả bài khớp thái dương hàm; "periodontitis" phải loại "apical periodontitis";
  "cavity" phải loại "oral cavity". Ghi các ca dễ khớp nhầm vào mục `[examples]` của nhóm (`match` / `no_match`); sau
  khi sửa, chạy `pytest`.
- **Mỗi cụm trong truy vấn Europe PMC của nhóm phải có trong từ khóa của nhóm.** Nếu không, bài tìm được nhờ cụm đó bị
  loại vì "lạc đề" ngay lúc crawl (và ở bước `process`).

## Cấu hình nguồn: `config/sources/<nguồn>.toml`

Mỗi nguồn một file. Mỗi nhóm lấy dữ liệu từ nguồn này có một mục `[<id nhóm>]`; nhóm không
có mục thì không dùng nguồn này. Khóa ở cấp gốc (trước mục đầu tiên) là tùy chọn mặc định cho mọi nhóm, mục của nhóm ghi
đè. Ví dụ `config/sources/europepmc.toml` (rút gọn):

```toml
pub_types = ["review", "systematic-review", "practice-guideline"]   # cấp gốc: mặc định cho mọi nhóm
year_from = 2010

[sau-rang]
queries = ['TITLE_ABS:"dental caries" OR TITLE_ABS:"tooth decay" ...', ...]

[hoi-mieng]
pub_types = ["review", "systematic-review", "practice-guideline", "randomized-controlled-trial", "clinical-trial"]
year_from = 2000                    # ghi đè riêng cho nhóm này
queries = ['TITLE_ABS:"halitosis" OR TITLE_ABS:"bad breath" ...']
```

| File | Khóa trong mục `[<nhóm>]` | Giá trị |
|---|---|---|
| `msd.toml` | `articles` | đường dẫn bài sau `/vi/professional/rối-loạn-nha-khoa/` |
| `medlineplus.toml` | `topics` | title của health topic |
| `qd3108.toml` | `diseases` | số thứ tự bệnh trong QĐ 3108 (1-57) |
| `nidcr.toml` | `pages` | đường dẫn sau `https://www.nidcr.nih.gov/health-info/` |
| `europepmc.toml` | `queries`, `pub_types`, `year_from`, `year_to`, `recent`, `min_hits`, `fulltext` | danh sách truy vấn Europe PMC; các khóa còn lại tùy chọn, xem bảng "Bộ lọc Europe PMC" bên dưới |
| `vinmec.toml` | `pages`, `skip_headings` | đường dẫn sau `https://www.vinmec.com/vie/` (`benh/...` hoặc `bai-viet/...`); tiêu đề mục bỏ qua (tùy chọn) |
| `tapchiyhoctphcm.toml` | `title_patterns`, `exclude_patterns`, `english_abstract` | regex chọn bài theo tiêu đề; regex loại bài (tùy chọn); lấy thêm tóm tắt tiếng Anh (tùy chọn, mặc định `false`) |
| `jmphue.toml` | `title_patterns`, `exclude_patterns`, `fulltext`, `keep_methods`, `languages`, `min_abstract_chars`, `evidence_patterns`, `min_hits` | regex chọn bài theo tiêu đề (viết cả tiếng Việt và tiếng Anh); các khóa còn lại tùy chọn, xem đầu file cấu hình |
| `<nguồn mới>.toml` | `CONFIG_KEY` và các khóa trong `OPTIONS` của module nguồn | xem đầu file `dental_data/sources/<nguồn>.py` |

`python -m dental_data list` cảnh báo file cấu hình không có crawler tương ứng (vd. gõ sai `europmc.toml`) và khóa không có
trong `CONFIG_KEY` / `OPTIONS` (vd. gõ sai `artcles`); mục mang id nhóm không tồn tại (vd. `[sau-rangg]`) bị báo lỗi ngay khi
đọc cấu hình. Lệnh `crawl` dừng nguồn có khóa sai.

**Bài chọn lọc**:
- Một bài khai báo ở nhiều nhóm được ghi vào thư mục của từng nhóm; HTML/XML gốc chỉ tải một lần (cache `data/raw/`).
- Một số bài nằm trong nhóm để phục vụ chẩn đoán phân biệt. Ví dụ: MSD "Viêm tủy" và QĐ 3108 số 9, 10, 11 ở nhóm `e-buot`,
  vì không nguồn tiếng Việt nào có bài riêng về ê buốt; NIDCR / MedlinePlus "Dry Mouth" ở nhóm `hoi-mieng` (khô miệng là
  nguyên nhân thường gặp của hôi miệng).

**Bộ lọc Europe PMC.** Bộ lọc của mỗi nhóm được dựng từ `pub_types`, `year_from`, `year_to` và luôn kèm: bài tiếng Anh, có
abstract, không phải bài đã bị rút lại (retracted). Bộ lọc được AND với mọi truy vấn của nhóm.

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `pub_types` | review, systematic-review, practice-guideline | loại bài (PUB_TYPE của Europe PMC) |
| `year_from`, `year_to` | 2010, 2026 | khoảng năm xuất bản |
| `recent` | 50 | số bài mới nhất lấy thêm mỗi truy vấn, ngoài `--max` bài sắp theo trích dẫn; 0 = không |
| `recent_pub_types` | systematic-review, meta-analysis, practice-guideline | loại bài của lượt bài mới nhất (bài mới chưa có trích dẫn nên chỉ lấy loại có mức bằng chứng cao); nhận thêm bài có tiêu đề ghi loại bài, vì bài mới thường chưa được gắn loại |
| `min_hits` | 3 | số lần abstract phải nhắc nhóm khi tiêu đề không khớp từ khóa của nhóm; ít hơn thì loại; 0 = không kiểm tra |
| `min_citations` | 0 (cấu hình hiện tại đặt 3) | bài xuất bản từ 3 năm trước trở về trước có ít trích dẫn hơn thì loại; 0 = không xét |
| `exclude_title` | `[]` (cấu hình hiện tại: nghiên cứu phòng thí nghiệm, động vật, gen / phân tử, hạt nano, ca lâm sàng) | regex; tiêu đề khớp thì loại |
| `fulltext` | `false` (cấu hình hiện tại đặt `true`) | tải toàn văn bài Open Access, như `--fulltext` |

| Nhóm | Loại bài | Năm | Lý do |
|---|---|---|---|
| sau-rang, viem-loi | review, systematic review, practice guideline | 2010–2026 | |
| viem-quanh-rang | systematic review, meta-analysis, practice guideline | 2010–2026 | Bỏ review tường thuật: truy vấn "periodontitis" kéo về nhiều review cơ chế / vật liệu |
| e-buot, hoi-mieng | như sau-rang + RCT, clinical trial | 2000–2026 | Nhóm có ít bài tổng quan |

### Sửa cấu hình xong thì chạy lại gì

| Đã sửa | Chạy lại |
|---|---|
| Bài trong `msd.toml` / `nidcr.toml` / `medlineplus.toml` / `qd3108.toml` / `vinmec.toml`, regex trong `tapchiyhoctphcm.toml` / `jmphue.toml` | `crawl <nguồn> --topic <nhóm>` (file của nguồn được ghi lại theo cấu hình mới) |
| **Thêm** truy vấn trong `europepmc.toml` | `crawl europepmc --topic <nhóm>` (chỉ tải bài mới) |
| **Sửa / bỏ** truy vấn, hoặc đổi `pub_types` / `year_from` / `year_to` / `min_hits` | `crawl europepmc --topic <nhóm> --fresh` (dựng lại file, bỏ bài không còn khớp) |
| Tùy chọn của một nguồn (khóa trong `OPTIONS`) | `crawl <nguồn> --topic <nhóm>` (Europe PMC: thêm `--fresh`) |
| Từ khóa trong `config/topics/<nhóm>.toml` | Không cần crawl lại; `process --topic all` (nhãn phụ của mọi nhóm và bộ lọc bài lạc đề tự cập nhật) |
| Mục `[process]` | `process --topic <nhóm>` |
| Mục `[examples]` | Không cần chạy gì ngoài `pytest` |
| Bất kỳ thay đổi nào ở trên | Sau cùng chạy `pytest`: kiểm tra từng file cấu hình nguồn (khóa, kiểu) và câu mẫu `[examples]` của từng nhóm. Không phải sửa file test nào |

## Mở rộng

### Thêm nguồn mới
Một nguồn gồm ba file:

| File | Nội dung |
|---|---|
| `dental_data/sources/<nguồn>.py` | crawler: cách tải và phân tích trang, làm sạch riêng của nguồn |
| `config/sources/<nguồn>.toml` | mỗi nhóm dùng nguồn này một mục `[<id nhóm>]`: danh sách bài / truy vấn, tùy chọn |
| `tests/sources/test_<nguồn>.py` | test của crawler, chạy offline trên HTML mẫu |

Chương trình tự nhận mọi module trong `dental_data/sources/` (trừ `base.py` và file bắt đầu bằng `_`); bước xử lý, thống
kê và test đọc thông tin của nguồn từ các khai báo trong module, nên thêm nguồn không phải sửa file nào khác.

1. Chép `dental_data/sources/_template.py` thành `dental_data/sources/<tên_nguồn>.py`, làm theo hướng dẫn ở đầu file. `NAME`
   phải trùng tên file (dấu `_` thành `-`): `nha_khoa_abc.py` → `NAME = "nha-khoa-abc"`.
2. Tạo `config/sources/<NAME>.toml`, mỗi nhóm bệnh lấy dữ liệu từ nguồn này một mục `[<id nhóm>]` (xem
   [Cấu hình nguồn](#cấu-hình-nguồn-configsourcesnguồntoml)).
3. Chép `tests/sources/test_template.py` thành `tests/sources/test_<tên_nguồn>.py`, thay HTML mẫu bằng HTML thật.
4. `python -m pytest`, `python -m dental_data list` (nguồn mới phải hiện ra cùng các nhóm dùng nó, không có `[warn]`),
   rồi `python -m dental_data crawl <NAME> --topic all`.

| Khai báo | Bắt buộc | Ý nghĩa |
|---|---|---|
| `NAME` | có | tên nguồn = tên file (dấu `_` thành `-`) = `config/sources/<NAME>.toml` = tên file `data/<nhóm>/<NAME>.jsonl` |
| `HELP` | có | mô tả một dòng cho `--help` |
| `CONFIG_KEY` | có | khóa danh sách chính trong mỗi mục `[<nhóm>]` của `config/sources/<NAME>.toml` (vd. `articles`, `pages`, `queries`) |
| `GROUP` | có | loại nguồn: `vi` (tiếng Việt), `en-web` (tiếng Anh phổ thông), `article` (bài báo khoa học). Dùng để chia nhóm trên hình thống kê |
| `add_arguments(p)`, `run(args, topic)` | có | tham số dòng lệnh riêng; crawl cho một nhóm và ghi `data/<nhóm>/<NAME>.jsonl` |
| `LABEL` | không | tên hiển thị trên hình và ở `list` (mặc định `NAME`) |
| `OPTIONS` | không | `{khóa: giá trị mặc định}`: tùy chọn đặt được trong `config/sources/<NAME>.toml`, đọc bằng `config_option(topic, NAME, OPTIONS, khóa)` |
| `clean_text(text)` | không | làm sạch riêng của nguồn ở bước `process` (bỏ trích dẫn, dòng rác...), chạy sau phần chuẩn hóa chung |

- Module thiếu khai báo bắt buộc, `NAME` khác tên file hoặc `GROUP` sai bị bỏ qua kèm `[warn]`, các nguồn khác vẫn chạy.
- Nguồn mới đứng sau 5 nguồn có sẵn trong thứ tự ưu tiên khi khử trùng lặp đoạn (xem bước 5 ở
  [Xử lý dữ liệu](#xử-lý-dữ-liệu-python--m-dental_data-process)).
- Mỗi nguồn có cách cào riêng (HTML, API, file XML, PDF...), nằm gọn trong crawler của nguồn. Trong một nguồn, cách cào có
  thể khác nhau giữa các nhóm bằng tùy chọn (`OPTIONS`): đặt ở cấp gốc của `config/sources/<nguồn>.toml` thì áp dụng cho mọi
  nhóm, đặt trong mục `[<nhóm>]` thì chỉ áp dụng cho nhóm đó. Ví dụ có sẵn: `pub_types`, `year_from` của Europe PMC.
- Hai crawler khác tên cho cùng một trang tạo ra hai nguồn riêng; bước khử trùng lặp không gộp bài giữa hai nguồn khác tên.

### Thêm nhóm bệnh mới
1. Chép file của một nhóm có sẵn thành `config/topics/<id>.toml`. Sửa `id` (phải trùng tên file), `order`, `name`, `name_en`,
   từ khóa, và mục `[examples]` (cần ít nhất một câu `match`).
2. Thêm mục `[<id>]` vào `config/sources/<nguồn>.toml` của mỗi nguồn có bài cho nhóm mới.
3. `python -m pytest`, `python -m dental_data list`, rồi crawl như bình thường (`crawl <nguồn> --topic <id>`).
4. Từ khóa của nhóm mới cũng dùng để gắn nhãn phụ cho đoạn văn của các nhóm khác, nên chạy lại `process --topic all`
   (không cần crawl lại).

## Các nguồn

| Nguồn | Nội dung lấy | Ngôn ngữ | Giấy phép |
|---|---|---|---|
| `msd` | MSD Manuals bản chuyên gia, các bài trong mục Rối loạn Nha khoa | vi | Bản quyền Merck, chỉ học tập / nghiên cứu |
| `medlineplus` | MedlinePlus health topics: Tooth Decay, Child Dental Health, Gum Disease, Bad Breath, Dry Mouth | en | ODbL 1.0 |
| `europepmc` | Europe PMC (chứa toàn bộ PubMed): 2–3 truy vấn mỗi nhóm, bộ lọc loại bài theo nhóm, toàn văn bài OA | en | Tùy bài (trường `license`) |
| `qd3108` | QĐ 3108/QĐ-BYT, các bệnh khai báo theo nhóm | vi | Văn bản hành chính nhà nước, ghi nguồn BYT |
| `nidcr` | NIDCR /health-info: tooth decay, fluoride, sealants, fillings, gum disease, oral hygiene, diabetes, dry mouth (gồm các bài hỏi-đáp Ask the Expert) | en | Public domain, ghi nguồn |
| `vinmec` | Vinmec: trang bệnh (`/vie/benh/`) và bài viết sức khỏe (`/vie/bai-viet/`) chọn lọc theo nhóm | vi | Bản quyền Vinmec, chỉ học tập / nghiên cứu |
| `tapchiyhoctphcm` | Tạp chí Y học TP.HCM (ĐH Y Dược TP.HCM): tóm tắt các bài có tiêu đề khớp regex của nhóm | vi | CC BY 4.0, ghi tác giả, tạp chí, năm, DOI |
| `jmphue` | Tạp chí Y Dược học (ĐH Y Dược Huế), 2011 - 2023: tóm tắt và toàn văn PDF các bài có tiêu đề khớp regex của nhóm, qua lọc chủ đề và chất lượng | vi, en | Bản quyền tạp chí, chỉ học tập / nghiên cứu; ghi tác giả, tạp chí, năm, DOI |

Kết quả của mọi nguồn: `data/<nhóm>/<nguồn>.jsonl`. Thêm nguồn mới: xem [Thêm nguồn mới](#thêm-nguồn-mới).

## Crawl: chạy lại

- Mỗi lần chạy xử lý một nhóm (`--topic <nhóm>`) hoặc lần lượt mọi nhóm (`--topic all`); file của nhóm khác không bị đụng.
- **MSD, NIDCR:**
  - Đọc lại HTML đã lưu trong `data/raw/` thay vì tải lại; `--refresh` để tải lại.
  - File JSONL của nhóm được ghi lại toàn bộ, nên sửa cấu hình xong chạy lại là danh sách bài được cập nhật.
- **QĐ 3108, MedlinePlus:** ghi lại toàn bộ file của nhóm mỗi lần chạy; dùng file đã tải trong `data/raw/` nếu có.
- **Vinmec:** như MSD (cache `data/raw/vinmec/`, `--refresh` để tải lại).
- **Tạp chí Y học TP.HCM:**
  - Lần chạy đầu dựng chỉ mục từ mục lục của mọi số (khoảng 460 trang, nghỉ 1 giây giữa các trang, cache
    `data/raw/tapchiyhoctphcm/issues/`). Các lần sau chỉ tải danh sách số và mục lục của số mới; `--topic all` dựng chỉ mục
    một lần cho mọi nhóm.
  - `--refresh-index` tải lại mục lục mọi số; `--refresh` tải lại trang bài (`data/raw/tapchiyhoctphcm/articles/`).
  - File của nhóm được ghi lại toàn bộ theo regex hiện tại: sửa `title_patterns` / `exclude_patterns` xong chạy lại là danh
    sách bài được cập nhật.
- **Tạp chí Y Dược học Huế (`jmphue`):**
  - Lần chạy đầu dựng chỉ mục từ mục lục của 85 số (cache `data/raw/jmphue/issues/`); trang bài và PDF cache ở
    `data/raw/jmphue/articles/`, `data/raw/jmphue/pdf/`. `--refresh-index` / `--refresh` để tải lại.
  - File của nhóm được ghi lại toàn bộ theo cấu hình hiện tại.
- **robots.txt:** MSD, NIDCR, Vinmec, Tạp chí Y học TP.HCM và Tạp chí Y Dược học Huế kiểm tra robots.txt trước khi tải.
  Không đọc được thì dừng. Tạp chí Y Dược học Huế không có robots.txt (404) nên phải chạy với `--ignore-missing-robots`.

### Europe PMC: chạy lại và dựng lại
- **Hai lượt mỗi truy vấn.** Lượt chính lấy tối đa `--max` (mặc định 300) bài **mới** theo `--sort` (mặc định số trích
  dẫn). Lượt sau lấy thêm tối đa `recent` (mặc định 50) bài mới xuất bản nhất: sắp theo trích dẫn gần như bỏ sót bài vài
  năm gần đây, vì bài cũ có nhiều thời gian được trích dẫn hơn. Mỗi bài ghi thứ hạng tìm ra nó trong trường `ranking`.
- **Không bao giờ tải trùng trong một nhóm.** Bài đã có trong `data/<nhóm>/europepmc.jsonl` (theo id) được bỏ qua và không
  tính vào giới hạn.
- **Mỗi lần chạy lại cùng lệnh** lấy thêm các bài kế tiếp theo thứ hạng.
  - `--max 0` lấy hết trong một lần (bỏ lượt bài mới nhất).
  - Hết kết quả thì log ghi `đã hết kết quả`.
- **Chất lượng hơn số lượng: bài bị loại ngay lúc crawl**, trước khi tải toàn văn, và không tính vào giới hạn. Một bài bị
  loại khi:
  - nhóm không phải chủ đề chính: tiêu đề không khớp từ khóa của nhóm và abstract nhắc nhóm ít hơn `min_hits` lần (MeSH /
    từ khóa tác giả không được tính, vì MeSH gắn cả cho bài chỉ nhắc nhóm làm bối cảnh);
  - tiêu đề khớp `exclude_title` (nghiên cứu phòng thí nghiệm, gen / phân tử, hạt nano, ca lâm sàng...);
  - chỉ nghiên cứu trên động vật (MeSH có "Animals" mà không có "Humans");
  - xuất bản từ 3 năm trước trở về trước mà có ít hơn `min_citations` trích dẫn;
  - đã bị rút lại (retracted).

  Log ghi từng bài `[skip] <lý do>: <tiêu đề>`, cuối mỗi nhóm có dòng tổng hợp
  `[filter] viem-loi: loại 1101 bài: lạc đề 1080, tiêu đề loại trừ 9, ít trích dẫn 8, ...`.
- **Log mỗi lượt:** `[query] e-buot: +300 bài mới (bỏ qua 120 đã có, loại 415)`.
- **Toàn văn** (bật bằng `fulltext = true` trong cấu hình hoặc `--fulltext`): bài Open Access có giấy phép trong
  `--licenses`. Cache `data/raw/europepmc/<PMCID>.xml`; bài không có toàn văn được đánh dấu `<PMCID>.missing` để không hỏi
  lại. Bài đã có trong file mà chưa có toàn văn (crawl trước đó chưa bật) được bổ sung toàn văn ở lần chạy sau.
- **Bài khớp truy vấn của nhiều nhóm** có mặt trong file của từng nhóm; toàn văn chỉ tải một lần.
- **`--fresh` dựng lại file của nhóm** theo cấu hình hiện tại. Dùng sau khi sửa / bỏ truy vấn hoặc đổi bộ lọc, để bài không
  còn khớp bị bỏ đi.
  - Crawler ghi vào file tạm `europepmc.jsonl.new`, chạy xong mới thay file cũ. Bị ngắt thì dữ liệu cũ còn nguyên; chạy lại
    đúng lệnh.
  - Toàn văn đã tải được đọc lại từ `data/raw/europepmc/`, nên chủ yếu chỉ tốn các request tìm kiếm.
  ```powershell
  python -m dental_data crawl europepmc --topic viem-quanh-rang --fresh
  ```
- **Thử một truy vấn mới** trước khi đưa vào cấu hình (`--query` thay cho truy vấn của nhóm, chỉ dùng với một nhóm). Truy
  vấn đặt trong nháy đơn, bên trong dùng nháy kép. Kết quả được ghi nối vào file của nhóm: muốn bỏ thì chạy lại `--fresh`.
  ```powershell
  python -m dental_data crawl europepmc --topic e-buot --query 'TITLE_ABS:"dentin hypersensitivity" AND TITLE_ABS:"laser"' --max 50
  ```

## Định dạng dữ liệu

**Tài liệu** (`data/<nhóm>/<nguồn>.jsonl`, `data/<nhóm>/processed/documents.jsonl`), mỗi dòng:
```
id, source, url, title, lang, license, topics[], sections[{heading, level, text}], full_text, fetched_at, crawl_commit, ...
```
- `crawl_commit`: mã commit git của mã nguồn lúc crawl (hậu tố `-dirty` nếu có file sửa chưa commit; rỗng nếu máy không
  có git). Tài liệu crawl trước khi có trường này không có `crawl_commit`.
- Trong `data/<nhóm>/<nguồn>.jsonl`, `topics` chỉ có một phần tử là nhóm đó. Sau `process`, `topics` có thêm các nhóm
  khác mà bài nói tới.
- Trường riêng của Europe PMC: `pmid, pmcid, doi, journal, year, authors, publication_types, mesh_terms, keywords,
  is_open_access, cited_by, has_fulltext, query` (truy vấn tìm ra bài), `filter` (bộ lọc đã dùng), `ranking` (thứ hạng
  tìm ra bài: `CITED desc` hoặc `P_PDATE_D desc`), `fulltext_tried` (đã thử tải toàn văn).
- Trường riêng của Tạp chí Y học TP.HCM: `title_en, authors, keywords, keywords_en, year, volume, issue, issue_label, doi,
  pdf_url, has_fulltext` (luôn `false`: chỉ lấy tóm tắt), `matched_pattern` (đoạn tiêu đề khớp regex). Vinmec: `page_type`
  (`benh` / `bai-viet`). Tạp chí Y Dược học Huế: `authors, keywords, year, volume, issue, first_page, issue_label, doi,
  pdf_url, has_fulltext` (`true` khi thân bài PDF đạt kiểm tra chất lượng), `matched_pattern`; `lang` theo ngôn ngữ của bài.
- Mã `id`: `msd-sau-rang`, `medlineplus-266`, `epmc-MED-12345`, `qd3108-09`, `nidcr-gum-disease`, `vinmec-sau-rang-4504`,
  `tapchiyhoctphcm-16028`, `jmphue-20406` (bài cũ không có số: `jmphue-<slug tiêu đề>`).
- `heading` ở QĐ 3108 và Europe PMC mang cả đường dẫn cha
  (`III. CHẨN ĐOÁN > 1. Viêm tủy có hồi phục > 1.1. Chẩn đoán xác định`), để mỗi mục tự đủ ngữ cảnh khi chia đoạn.
- File `.csv` cùng tên: mỗi dòng là một mục.

## Xử lý dữ liệu: `python -m dental_data process`

Bước này biến dữ liệu crawl của một nhóm thành các đoạn văn (chunk) dùng cho RAG và fine-tune embedding.
- Đọc `data/<nhóm>/<nguồn>.jsonl` của mọi nguồn có dữ liệu, không sửa dữ liệu đã crawl.
- Mỗi lần chạy dựng lại toàn bộ `data/<nhóm>/processed/` của nhóm đó; nhóm khác không bị đụng. Crawl thêm xong chỉ cần chạy
  lại.

```powershell
python -m dental_data process --topic hoi-mieng                       # một nhóm
python -m dental_data process --topic all                             # lần lượt mọi nhóm
python -m dental_data process --topic e-buot --max-chars 2000         # thử tham số khác, không sửa cấu hình
```

**Tham số**: thứ tự ưu tiên là tham số dòng lệnh > mục `[process]` trong `config/topics/<nhóm>.toml` > mặc định
(`DEFAULTS` trong `dental_data/pipeline/process/runner.py`). Thử bằng dòng lệnh, ưng thì ghi vào `[process]` của nhóm để
lần sau (và người khác) chạy ra cùng kết quả. Cuối mỗi file cấu hình nhóm có sẵn mẫu, bỏ dấu `#` để dùng:
```toml
[process]
max_chars = 1200          # đoạn ngắn hơn mặc định
min_topic_hits = 1        # lọc Europe PMC lỏng hơn
```

| Khóa trong `[process]` | Dòng lệnh | Mặc định | Ý nghĩa |
|---|---|---|---|
| `max_chars` | `--max-chars` | 1600 | độ dài tối đa một đoạn (ký tự) |
| `min_chars` | `--min-chars` | 400 | mục ngắn hơn được gộp với mục kế tiếp |
| `overlap` | `--overlap` | 200 | số ký tự chồng lấn khi cắt mục dài |
| `min_topic_hits` | `--min-topic-hits` | 2 | Europe PMC: số lần abstract phải nhắc nhóm khi tiêu đề không khớp |
| `min_body_density` | `--min-body-density` | 5.0 | bài toàn văn có tiêu đề lạc đề: dưới mức này (lần / 10.000 ký tự) chỉ giữ abstract; 0 = tắt |
| `max_chunks_per_doc` | `--max-chunks-per-doc` | 40 | số đoạn tối đa mỗi bài toàn văn; 0 = không giới hạn |
| `keep_methods` | `--keep-methods` / `--no-keep-methods` | `false` | giữ mục Methods của Europe PMC |

Sai tên khóa hoặc sai kiểu giá trị (vd. `max_chars = "1200"`) thì lệnh dừng và báo đúng file, đúng khóa.

Các bước (mỗi bước một file trong `dental_data/pipeline/process/`):
1. **Làm sạch** (`clean.py`, mọi nguồn):
   - Unicode NFC, bỏ ký tự ẩn, thẻ HTML, thực thể `&lt;`.
   - Chuẩn hóa gạch đầu dòng về `- `.
   - Bỏ dòng bản quyền ảnh `©` và hàng bảng rỗng.
   - Làm sạch riêng của nguồn: hàm `clean_text` trong module nguồn (`dental_data/sources/<nguồn>.py`). Europe PMC bỏ trích
     dẫn `[1, 2]`, `(3, 5, 7–9)`, `(Table 2)`, `(Smith et al. 2019)` và câu bản quyền cuối abstract; MSD bỏ mục lục đầu
     bài; MedlinePlus bỏ dòng ghi cơ quan nguồn (crawler mới đã bỏ ngay khi crawl, hàm này giữ cho dữ liệu cũ).
2. **Lọc mục** (`clean.py`): bỏ tài liệu tham khảo, lời cảm ơn, tài trợ, xung đột lợi ích... Bỏ cả mục Methods của Europe
   PMC (trừ khi `keep_methods`).
3. **Gắn nhãn tài liệu** (`filtering.py`): nhãn từ crawler ∪ các nhóm có từ khóa khớp tiêu đề hoặc MeSH/keyword.
4. **Lọc bài Europe PMC lạc đề** (`filtering.py`): bài chỉ được giữ trong dataset của nhóm khi có bằng chứng về chính nhóm
   đó: tiêu đề khớp từ khóa của nhóm, hoặc abstract khớp ít nhất `min_topic_hits` (mặc định 2) lần, hoặc MeSH/keyword khớp
   và abstract nhắc nhóm ít nhất 1 lần. Ví dụ bài tìm được qua truy vấn của `sau-rang` nhưng chỉ nói về hôi miệng bị loại
   khỏi dataset `sau-rang`. Nhãn của bài được giữ cũng xác minh theo cách này cho mọi nhóm.
5. **Khử trùng lặp** (`dedup.py`): gộp bài cùng `id`, cùng DOI (kể cả `.pub2`, `.pub3` của Cochrane) hoặc cùng tiêu đề, gộp
   luôn nhãn. Đoạn văn giống hệt nhau chỉ giữ một; nguồn đứng trước trong thứ tự ưu tiên (`qd3108`, `msd`, `nidcr`,
   `medlineplus`, `europepmc`, rồi nguồn mới theo tên) được giữ.
6. **Chia đoạn** (`chunk.py`) theo mục:
   - Mục dài hơn `max_chars` được cắt theo đoạn văn rồi theo câu, chồng lấn `overlap` ký tự.
   - Mục ngắn hơn `min_chars` được gộp với mục kế tiếp.
   - Mỗi đoạn mang nhãn tài liệu ∪ các nhóm được nhắc trong chính đoạn đó. Ví dụ: đoạn về ê buốt trong bài sâu răng có cả
     `sau-rang` và `e-buot`.
7. **Bài Europe PMC toàn văn** (`filtering.py`, `chunk.py`):
   - Tiêu đề không khớp nhóm nào và thân bài nhắc nhóm ít hơn `min_body_density` lần / 10.000 ký tự: chỉ giữ abstract.
   - Tiêu đề không khớp nhóm nào: bỏ các đoạn thân bài không nhắc nhóm nào.
   - Mỗi bài tối đa `max_chunks_per_doc` đoạn, ưu tiên abstract rồi đến đoạn nhắc nhóm nhiều nhất.

Đầu ra `data/<nhóm>/processed/`:

| File | Nội dung |
|---|---|
| `chunks.jsonl` (+ `.csv`) | Các đoạn văn: dataset fine-tune mô hình embedding của nhóm |
| `documents.jsonl` | Tài liệu sau làm sạch, gắn nhãn, lọc |
| `rejected.jsonl` | Bài bị loại kèm `reason`, `topics`, `query`, dùng để rà lại bộ lọc và truy vấn |
| `process_report.json` | Nhóm, tham số đã dùng, số liệu từng bước của lần chạy (theo nguồn, theo nhãn nhóm, lý do loại, số mục/đoạn bị bỏ); phiên bản mã nguồn lúc xử lý (`process_commit`) và lúc crawl (`crawl_commits`), cấu hình nguồn của nhóm (`source_config`) |

Mỗi dòng `chunks.jsonl`:
```
id            qd3108-09#002  (= doc_id#số thứ tự)
doc_id, source, url, lang, license, title
topics        ["sau-rang", "e-buot"]
heading       III. CHẨN ĐOÁN > 2. Chẩn đoán phân biệt  (rỗng = phần mở đầu bài)
text          nội dung đoạn, chưa kèm tiêu đề
chars         số ký tự của text
hash          16 ký tự đầu của sha1(text), không đổi khi nội dung không đổi
```
Khi embed hoặc đưa vào prompt, nên ghép ngữ cảnh: `f"{title} > {heading}\n{text}"`.

**Sửa một bước xử lý**: sửa đúng file của bước đó, thêm test vào `tests/test_process.py`, chạy `pytest`, rồi
`process --topic all` và so `process_report.json` trước / sau để thấy thay đổi ảnh hưởng tới nhóm nào. Luật làm sạch chỉ áp dụng cho một nguồn thì
đặt trong `clean_text` của nguồn đó, không đặt trong `clean.py`.

## Thống kê mô tả: `python -m dental_data stats`

Đọc `data/<nhóm>/processed/` của mọi nhóm đã chạy `process` (nhóm chưa chạy được báo `[skip]`), rồi tạo hai loại đầu ra:
- `data/corpus_stats.json`: số liệu theo nguồn, nhóm, loại bài, năm, giấy phép, độ dài đoạn. Số liệu từng nhóm lấy từ
  dataset của nhóm đó; số liệu toàn kho đếm mỗi bài một lần dù bài có mặt ở nhiều nhóm.
- `data_pipeline/docs/figures/`: 3 hình (PNG 300 dpi và PDF) cho báo cáo. Phần vẽ hình cần `matplotlib`; thêm `--no-figures` để
  bỏ qua. Hình 1 chia đoạn văn theo loại nguồn (`GROUP` của từng module nguồn: tiếng Việt, tiếng Anh phổ thông, bài báo
  toàn văn / chỉ abstract), tên nguồn trong chú thích lấy từ `LABEL`; nguồn mới tự vào đúng nhóm.

Chạy lại sau mỗi lần `process`.

## Tham số các lệnh

Xem đầy đủ bằng `--help`, ví dụ `python -m dental_data crawl europepmc --help`.

**Mọi lệnh `crawl <nguồn>`, `crawl all` và `process`**: `--topic <nhóm>` (bắt buộc) chọn một nhóm, `--topic all` = lần lượt mọi
nhóm.

`python -m dental_data list`: liệt kê nhóm -> nguồn dùng cho nhóm và nguồn -> nhóm dùng nguồn, không có tham số.

| Lệnh | Tham số | Mặc định | Ý nghĩa |
|---|---|---|---|
| `crawl all` | `--fulltext` | tắt | Europe PMC: tải toàn văn bài OA (cấu hình hiện tại đã bật bằng `fulltext = true`) |
| | `--max N` | 300 | Europe PMC: số bài mới tối đa mỗi truy vấn |
| `crawl msd` / `crawl nidcr` | `--delay S` | 2,5 / 2,0 | giây nghỉ giữa các request |
| | `--refresh` | tắt | tải lại cả bài đã có HTML trong `data/raw/` |
| | `--ignore-missing-robots` | tắt | vẫn chạy khi không đọc được robots.txt |
| `crawl qd3108` | `--refresh` | tắt | tải lại trang vnras |
| | `--no-pdf` | tắt | không tải PDF gốc |
| `crawl medlineplus` | (không có) | | |
| `crawl vinmec` | `--delay S` | 2,0 | giây nghỉ giữa các request |
| | `--refresh`, `--ignore-missing-robots` | tắt | như MSD |
| `crawl tapchiyhoctphcm` | `--delay S` | 1,0 | giây nghỉ giữa các request |
| | `--refresh` | tắt | tải lại trang bài đã có trong `data/raw/tapchiyhoctphcm/articles/` |
| | `--refresh-index` | tắt | tải lại mục lục mọi số (mặc định chỉ tải số mới) |
| | `--ignore-missing-robots` | tắt | như MSD |
| `crawl jmphue` | `--delay S` | 1,5 | giây nghỉ giữa các request |
| | `--fulltext` | `fulltext` trong cấu hình (đang bật) | tải PDF và thêm thân bài sau tóm tắt |
| | `--refresh`, `--refresh-index` | tắt | như Tạp chí Y học TP.HCM |
| | `--ignore-missing-robots` | tắt | **bắt buộc**: site không có robots.txt |
| `crawl europepmc` | `--max N` | 300 | số bài **mới** tối đa mỗi truy vấn; 0 = lấy hết |
| | `--fresh` | tắt | dựng lại file của nhóm theo cấu hình hiện tại |
| | `--recent N` | `recent` của nhóm (50) | số bài mới nhất lấy thêm mỗi truy vấn; 0 = không |
| | `--fulltext` | `fulltext` của nhóm | tải toàn văn bài OA có giấy phép trong `--licenses` |
| | `--licenses` | `cc0,cc by,cc by-sa,cc by-nc,cc by-nc-sa` | giấy phép được lấy toàn văn (mặc định loại `-nd`) |
| | `--sort` | `CITED desc` | thứ hạng của lượt chính: `P_PDATE_D desc` = mới xuất bản trước; `''` = mặc định của Europe PMC |
| | `--query Q` | | truy vấn riêng (lặp lại được), thay truy vấn của nhóm; chỉ dùng với một nhóm |
| | `--filter F` | bộ lọc của nhóm | bộ lọc dùng cho mọi truy vấn, thay bộ lọc dựng từ `pub_types` / năm; `''` = không lọc |
| | `--delay S` | 0,2 | giây nghỉ giữa các request |
| `process` | `--topic <nhóm>` | (bắt buộc) | nhóm cần xử lý; `all` = lần lượt mọi nhóm |
| | `--max-chars`, `--min-chars`, `--overlap`, `--min-topic-hits`, `--min-body-density`, `--max-chunks-per-doc`, `--keep-methods` | mục `[process]` của nhóm, rồi mặc định | xem bảng ở [Xử lý dữ liệu](#xử-lý-dữ-liệu-python--m-dental_data-process) |
| `stats` | `--no-figures` | tắt | chỉ ghi `corpus_stats.json`, không vẽ hình |
| `pack <nguồn>` | `--with-raw` | tắt | kèm HTML / XML / PDF gốc trong `data/raw/<nguồn>/` vào `data/packs/<nguồn>.zip` |
| `unpack <file.zip>` | (không có) | | giải nén gói vào `data/` |

## Xử lý sự cố

| Thông báo | Cách xử lý |
|---|---|
| `không đọc được .../robots.txt - dừng để an toàn` | Kiểm tra mạng. Nếu chắc chắn trang cho phép crawl thì thêm `--ignore-missing-robots` |
| `nhóm không tồn tại: ...` | Sai id trong `--topic`. Các id đúng in ở cuối thông báo, hoặc xem `python -m dental_data list` |
| `nhóm ... chưa dùng nguồn ...` | `config/sources/<nguồn>.toml` chưa có mục `[<nhóm>]`; thêm mục nếu nguồn có bài cho nhóm đó |
| `không nhóm nào dùng nguồn ...` | `config/sources/<nguồn>.toml` chưa có hoặc chưa có mục nhóm nào |
| `--query chỉ dùng với --topic <một nhóm>` | Khi dùng `--query` phải chọn đúng một nhóm |
| `config/sources/europepmc.toml [...] pub_types: loại bài ... sai` / `year_from ... lớn hơn year_to` / `exclude_title có regex lỗi` | Loại bài phải viết thường, nối bằng `-` (vd. `systematic-review`); năm bắt đầu không được sau năm kết thúc; sửa regex được nêu |
| `config/sources/<nguồn>.toml [...]: không có khóa ...` / `... sai kiểu` | Gõ sai tên khóa hoặc sai kiểu giá trị; khóa đúng in ở cuối thông báo |
| `...toml: không có nhóm [...]` | Mục trong file cấu hình nguồn mang id nhóm không tồn tại (gõ sai id?) |
| `mục [...] không thuộc file nhóm` | Cấu hình nguồn đặt nhầm trong `config/topics/<nhóm>.toml`; chuyển sang `config/sources/<nguồn>.toml`, mục `[<nhóm>]` |
| `id = ... phải trùng tên file` / `thiếu hoặc rỗng trường ...` / `không đọc được ...` | Sửa file cấu hình được nêu trong thông báo (lỗi cú pháp TOML, thiếu trường) |
| `[warn] bỏ qua nguồn ....py ...` | File nguồn bị bỏ qua (lỗi cú pháp, thiếu khai báo bắt buộc, `NAME` khác tên file, `GROUP` sai); các nguồn khác vẫn chạy. Sửa file theo `sources/_template.py` |
| `[warn] ...: không có crawler cho config/sources/....toml` | Tên file cấu hình nguồn không khớp crawler nào (gõ sai tên file?) |
| `[...] ... phải là danh sách [...]` | Viết nhầm `articles = "a"`, cần `articles = ["a"]` |
| `regex lỗi trong từ khóa ...` | Sửa từ khóa trong file cấu hình nhóm (thiếu ngoặc, ký tự đặc biệt chưa escape) |
| `[warn] không có chủ đề tiếng Anh '...'` | Tên chủ đề trong `config/sources/medlineplus.toml` sai chính tả |
| `[warn] bỏ qua ...: không có trong sitemap NIDCR` | Đường dẫn NIDCR sai hoặc trang đã bị gỡ |
| `[warn] 404: https://www.vinmec.com/vie/...` | Đường dẫn trong `config/sources/vinmec.toml` sai hoặc bài đã bị gỡ; tìm lại trong sitemap Vinmec |
| `config/sources/tapchiyhoctphcm.toml [...]: regex lỗi ...` | Sửa regex trong `title_patterns` / `exclude_patterns` (thiếu ngoặc, ký tự đặc biệt chưa escape) |
| `[warn] bỏ toàn văn ...: PDF bị cụt / không có lớp chữ / thân bài dưới ... ký tự` | `jmphue`: PDF không đạt kiểm tra chất lượng; bài vẫn được lưu với tóm tắt (`has_fulltext = false`) |
| `[plan] <nhóm>: 0 bài khớp tiêu đề` | Regex trong `title_patterns` quá hẹp; thử regex trên danh sách tiêu đề (xem [Lưu ý từng nguồn](#lưu-ý-từng-nguồn)) |
| `[warn] toàn văn PMC...: too many 500 error` | Lỗi máy chủ Europe PMC. Bài vẫn được lưu, chỉ thiếu toàn văn |
| `[process] không có tham số ...` / `[process] ... không hợp lệ` | Sai tên khóa hoặc kiểu giá trị trong mục `[process]` của file cấu hình nhóm; tên khóa đúng in ở cuối thông báo |
| `[skip] ...: chưa có dữ liệu crawl` | Nhóm chưa có `data/<nhóm>/<nguồn>.jsonl`; chạy `crawl` (hoặc `unpack` gói của các nguồn) trước `process` |
| `chưa có dữ liệu của nguồn ...` (khi `pack`) | Chưa crawl nguồn đó trên máy này |
| Tiếng Việt in ra bị lỗi font | Dùng Windows Terminal hoặc PowerShell 7 |

## Kiểm thử
```powershell
python -m pytest
```
Test chạy offline, gồm:
- cấu hình thật: mỗi file `config/sources/<nguồn>.toml` một test (khóa, kiểu, danh sách không rỗng), mỗi nhóm một test
  `[process]` và các câu mẫu `[examples]`;
- đọc cấu hình (`config/topics/` + `config/sources/`, khóa mặc định cấp gốc, lỗi id nhóm) trên thư mục tạm;
- parser của từng nguồn (fixture HTML/XML nhỏ);
- crawler Europe PMC với API giả (`--max`, `--fresh`, bộ lọc của nhóm, bài thuộc hai nhóm, cache toàn văn);
- tự nhận module nguồn, file mẫu `_template.py`;
- gắn nhãn, lọc, khử trùng lặp, chia đoạn; tham số `[process]` của nhóm; chạy `process` cho một nhóm với dữ liệu giả;
- CLI (`--topic`, `list`, `crawl all`, `process`, `pack` / `unpack`).

Test của phần dùng chung đọc bản chụp cấu hình trong `tests/fixtures/` (`topics/`, `sources/`), không đọc cấu hình thật.

## Lưu ý từng nguồn
- **MSD**:
  - Tiếng Việt chỉ còn bản chuyên gia; bản phổ thông `/vi/home` chuyển hướng.
  - Không có bài riêng về ê buốt (cả bản tiếng Anh).
  - Đường dẫn bài xem trong sitemap `/vi/sitemaps/professional-topic.xml.gz`.
- **MedlinePlus**:
  - Chỉ dùng health topics (ODbL). Không có chủ đề riêng cho ê buốt.
  - Mỗi chủ đề chỉ có phần tóm tắt (vài trăm đến vài nghìn ký tự); chủ đề chỉ gồm lời khuyên chung (Dental Health) không
    dùng.
  - Danh sách lồng nhau giữ cấp ý: ý con ghi bằng `+ ` (bước process giữ `+`, bỏ thụt lề).
  - Bách khoa MedlinePlus (`/ency/`) thuộc bản quyền A.D.A.M. nên không dùng.
- **Europe PMC**:
  - Truy vấn dùng `TITLE_ABS`, vì trường `MESH` cho kết quả thiếu và nhiễu.
  - Toàn văn chỉ lấy với giấy phép trong `--licenses` (mặc định loại `-nd`, No Derivatives).
  - Abstract của bài không Open Access thuộc bản quyền nhà xuất bản, chỉ dùng cho nghiên cứu.
  - Không gọi trực tiếp PubMed (NCBI E-utilities), vì Europe PMC đã chứa toàn bộ PubMed.
- **NIDCR**:
  - Danh sách trang trong sitemap `https://www.nidcr.nih.gov/sitemap.xml` (đường dẫn sau `/health-info/`).
  - Lọc ngay khi crawl: số trích dẫn, video, bìa ấn phẩm, mục "Ask the Expert" / "Fast Facts" chỉ dẫn sang trang khác,
    References ở mọi cấp, câu mời đọc / tải tài liệu. Đoạn ngắt bằng `<br><br>` được tách dòng; câu hỏi in đậm của bài
    hỏi-đáp thành tiêu đề mục; chú thích ảnh minh họa từng bước (cách dùng chỉ nha khoa) được giữ.
  - Trang có dưới 300 ký tự nội dung (trang mục lục chỉ có liên kết) bị bỏ.
- **QĐ 3108**:
  - Đọc bản HTML do vnras.com đăng lại, vì PDF trích xuất bị lỗi font ("ƣ").
  - Bản đăng lại có tiêu đề thiếu dấu cách ("1.Nguyên tắc"), tiêu đề viết liền nội dung ("2. Chẩn đoán phân biệt: ...")
    và lỗi chính tả ("CHÂN ĐOÁN", "Chuẩn đoán"); parser nhận và sửa các trường hợp này. Bảng dàn hàng bằng nhiều `<p>` trong
    một ô (bảng +/– chẩn đoán phân biệt) được tách lại thành từng hàng.
  - PDF gốc lưu ở `data/raw/qd3108/qd3108.pdf` để đối chiếu.
  - Không có bài riêng về hôi miệng.
- **Vinmec**:
  - Trang bệnh (`/vie/benh/<tên>-<số>`) có cấu trúc cố định (tổng quan, nguyên nhân, triệu chứng, đối tượng nguy cơ, phòng
    ngừa, chẩn đoán, điều trị); bài viết (`/vie/bai-viet/<tên>-vi`) gồm cả bài hỏi đáp với bác sĩ.
  - Danh sách bài: sitemap `https://www.vinmec.com/sitemap.xml` (`diseases-vi-1.xml`, `posts-vi-1.xml` ... `posts-vi-87.xml`).
    Đường dẫn trong cấu hình là phần sau `/vie/` của `<loc>`.
  - Bỏ: mục lục đầu bài, danh sách "Xem thêm" cuối bài, đoạn đặt lịch khám / hotline, khung "Chủ đề".
  - Không có trang bệnh riêng về ê buốt; nhóm `e-buot` dùng trang bệnh "Mòn răng" cùng các bài viết.
- **Tạp chí Y học TP.HCM**:
  - Trang chỉ có tìm kiếm qua Google, nên crawler chọn bài theo regex trên tiêu đề (không phân biệt hoa thường, có ranh giới
    từ, như từ khóa của nhóm). Tiêu đề các số cũ viết hoa toàn bộ.
  - Chỉ lấy tóm tắt trên trang HTML; toàn văn chỉ có ở PDF (`pdf_url`).
  - Nhiều bài là nghiên cứu in vitro / vật liệu (vd. tế bào dây chằng nha chu); loại bằng `exclude_patterns` nếu không cần.
  - Mỗi cụm trong `title_patterns` nên có trong từ khóa của nhóm (`config/topics/<nhóm>.toml`), để đoạn văn được gắn đúng
    nhãn ở bước `process`.
- **Tạp chí Y Dược học Huế (`jmphue`)**:
  - Kho `https://jmp.huemed-univ.edu.vn` dừng ở Tập 13 số 4 (2023); các số sau nằm ở `https://huejmp.vn` (nền tảng OJS
    khác, chưa có crawler). Tạp chí song ngữ: mỗi bài một ngôn ngữ, tóm tắt trên trang theo ngôn ngữ của bài.
  - Tiêu đề trên toàn bộ 1570 bài được soát thủ công khi viết cấu hình: khoảng 25 bài thuộc 4 nhóm, không có bài về hôi
    miệng. Một số link trên mục lục bị hỏng (`article.php?idbb=0`, kể cả DOI cũng trỏ tới trang trống) và bị bỏ.
  - Lọc chất lượng (dữ liệu dùng để fine-tune): bỏ bài in vitro / động vật / implant / phục hình / nội nha
    (`exclude_patterns`), tóm tắt quá ngắn (`min_abstract_chars`), bài lạc đề (tiêu đề hoặc tóm tắt phải nhắc nhóm, như
    Tạp chí Y học TP.HCM). Bài khảo sát chung ("bệnh răng miệng") chỉ được giữ ở nhóm mà tóm tắt thật sự nói tới.
  - Toàn văn PDF (`dental_data/sources/jmphue/pdf.py`): tách mục theo tiêu đề tiếng Việt / tiếng Anh, bỏ mục Đối tượng và
    phương pháp (`keep_methods = true` để giữ), bảng, chú thích bảng / hình, câu bị cụt và tài liệu tham khảo (kể cả danh
    sách không có tiêu đề). PDF scan, PDF bị cụt hoặc thân bài dưới 1500 ký tự: chỉ giữ tóm tắt.

## Lưu ý pháp lý
Nội dung MSD thuộc bản quyền Merck & Co., Inc., nội dung Vinmec thuộc bản quyền Vinmec: chỉ dùng cá nhân, học tập hoặc
nghiên cứu nội bộ. Dùng thương mại hoặc đăng lại cần xin phép. Bài của Tạp chí Y học TP.HCM theo CC BY 4.0: khi dùng phải
ghi tác giả, tiêu đề, tên tạp chí, năm xuất bản và DOI. Tạp chí Y Dược học Huế không công bố giấy phép mở: chỉ dùng học tập /
nghiên cứu, ghi tác giả, tiêu đề, tên tạp chí, năm xuất bản và DOI. Các nguồn khác xem cột giấy phép ở trên và trường `license` trong dữ liệu.
