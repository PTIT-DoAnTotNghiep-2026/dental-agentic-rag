# finetune

Phần huấn luyện và đánh giá mô hình của hệ thống [dental-agentic-rag](../README.md):
- **Embedding (Tool 1):** mỗi nhóm bệnh một mô hình bge-m3 fine-tune riêng.
- **LLM điều phối:** một mô hình Qwen3.5 fine-tune bằng LoRA cho 3 chế độ ROUTE, CHECK, ANSWER.

Huấn luyện chạy trên GPU đám mây (molab). Code trong thư mục này đưa dữ liệu lên Hugging Face, lưu kết quả từng lần chạy
và đo mô hình.

Dữ liệu huấn luyện do `data_pipeline` tạo, gồm sinh câu hỏi, đào hard negative, dựng và tách dữ liệu SFT (module
`dental_data.finetune`, xem [../data_pipeline/dental_data/finetune/README.md](../data_pipeline/dental_data/finetune/README.md)).
Phần này chỉ đọc file đầu ra trong `../data_pipeline/data/data_final/`, không import code của `data_pipeline`.

## Cài đặt

Windows (PowerShell), trong thư mục `finetune/`:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
hf auth login
```

## Cấu trúc

```
finetune/
  scripts/
    upload_finetune_data.py           đưa dữ liệu embedding tách ngôn ngữ lên dataset riêng tư trên Hugging Face (ghi đè)
    save_finetune_run.py              gắn tag một lần fine-tune embedding, chép báo cáo về reports/embedding/
    upload_orchestrator_data.py       đưa dữ liệu SFT của LLM điều phối lên dataset riêng tư trên Hugging Face
    benchmark_orchestrator_models.py  đo các mô hình Ollama trên 3 chế độ (một file, chạy được ở máy khác)
    benchmark_system.py               đánh giá end-to-end cả hệ thống; code của hệ thống lấy từ ../system/dental_rag
    benchmark_system_laptop.py        đo hiệu năng trên máy báo cáo (RTX 4050 6 GB), dùng chung luồng với benchmark_system.py
    benchmark_fusion.py               so sánh các cách gộp vector + BM25 của Tool 1
    benchmark_relevance.py            benchmark truy hồi với nhãn liên quan nhiều mức (pooling), cho mô hình nhúng và
                                      toàn hệ thống
    benchmark_e2e_judge.py            chấm phần end-to-end bằng nhãn nhiều mức (LLM-as-a-Judge)
    upload_benchmark_code.py          đưa package dental_rag và các script benchmark lên dataset riêng tư cho notebook molab
  notebooks/
    emb/                              fine-tune mô hình nhúng cho từng nhóm bệnh trên molab
      finetune_embedding_bge_m3.ipynb       bge-m3 (mô hình dùng trong hệ thống)
      finetune_embedding_e5_large.ipynb     multilingual-e5-large (để so sánh)
      finetune_embedding_qwen3_0_6b.ipynb   Qwen3-Embedding-0.6B (để so sánh)
    llm/                              fine-tune LoRA cho LLM điều phối trên molab
      finetune_orchestrator_qwen3_5_4b.ipynb       Qwen3.5-4B (mô hình dùng trong hệ thống)
      finetune_orchestrator_qwen3_5_2b.ipynb       Qwen3.5-2B (để so sánh)
      finetune_orchestrator_medgemma_1_5_4b.ipynb  MedGemma-1.5-4B (để so sánh)
    eval/                             đánh giá và chạy thử hệ thống trên molab
      benchmark_system_molab.ipynb      chạy benchmark_system.py, đẩy kết quả lên Hugging Face
      benchmark_relevance_molab.ipynb   chạy bước gom ứng viên của benchmark_relevance.py
      chat_demo_molab.ipynb             hỏi đáp thử toàn hệ thống qua khung chat, đổi mô hình bằng nút chọn
  reports/                            (không có trong git) báo cáo các lần chạy: embedding/, orchestrator/, system/
```

Code của hệ thống hỏi đáp (luồng ROUTE → Tool 1 / Tool 2 → CHECK → ANSWER, CSDL hỏi đáp) nằm ở
[../system/](../system/README.md). Các script `benchmark_system*.py`, `benchmark_fusion.py`, `benchmark_relevance.py` import
package đó, nên mọi phép đo dùng cùng một bản code.

## Fine-tune embedding trên molab

Notebook [notebooks/emb/finetune_embedding_bge_m3.ipynb](notebooks/emb/finetune_embedding_bge_m3.ipynb) huấn luyện riêng một bản
bge-m3 cho mỗi nhóm bệnh trong `GROUPS`, trên bộ tách ngôn ngữ (`query_vi` với đoạn tiếng Việt, `query_en` với đoạn tiếng
Anh):

1. Tải dữ liệu từ `<tài khoản>/dental-embedding-finetune`, kiểm tra mọi positive / negative có trong `chunks.jsonl` và cùng
   ngôn ngữ với câu hỏi.
2. Đo mô hình gốc (epoch 0) trên dev, test và 500 câu train.
3. Huấn luyện bằng InfoNCE: mỗi câu hỏi so với positive của nó, `NUM_NEG` hard negative lấy ngẫu nhiên trong 15 negative đã
   đào, và mọi đoạn khác trong lô. Mỗi lô chỉ có một ngôn ngữ. Đoạn là positive của chính câu hỏi không bị tính là negative.
4. Sau mỗi `EVAL_STEPS` bước và ở cuối mỗi epoch, đo hit@1, hit@3, hit@5, hit@10, mrr@10 trên dev. Câu hỏi chỉ tìm trong
   kho cùng ngôn ngữ, cùng cách tính hạng với `mining.json`. Giữ bản có `mrr@10` dev (cả hai ngôn ngữ) cao nhất.
5. Đẩy mô hình lên `<tài khoản>/bge-m3-ft-<nhóm>` (ghi đè), vector chunk lên `emb/bge-m3-ft-<nhóm>/` và báo cáo lên
   `<nhóm>/finetune_report.json` của dataset. Không epoch nào tốt hơn mô hình gốc thì chỉ đẩy báo cáo.

Cách chạy: tải notebook lên molab, chọn GPU, chạy từ Ô 1, nhập token Hugging Face (quyền Write) ở Ô 3, bấm nút ở Ô 6. Chạy
thử một nhóm: đặt `GROUPS = ["hoi-mieng"]` ở Ô 2.

Hai notebook so sánh dùng cùng dữ liệu, cùng siêu tham số và cùng quy trình, chỉ khác cách mô hình tạo vector:

| Notebook | Mô hình gốc | Vector | Tiền tố |
|---|---|---|---|
| [finetune_embedding_e5_large.ipynb](notebooks/emb/finetune_embedding_e5_large.ipynb) | `intfloat/multilingual-e5-large` | trung bình các token | `query: ` / `passage: ` |
| [finetune_embedding_qwen3_0_6b.ipynb](notebooks/emb/finetune_embedding_qwen3_0_6b.ipynb) | `Qwen/Qwen3-Embedding-0.6B` | token cuối `<\|endoftext\|>`, đệm bên trái | `Instruct: ...\nQuery:` cho câu hỏi, đoạn văn không tiền tố |

Kết quả đẩy lên `<tài khoản>/<MODEL_TAG>-ft-<nhóm>`, `emb/<MODEL_TAG>-ft-<nhóm>/` và `<nhóm>/finetune_report_<MODEL_TAG>.json`,
không ghi đè file của bge-m3. Khi đo lại hoặc dùng các mô hình này, câu hỏi và đoạn văn phải được thêm đúng tiền tố như lúc
huấn luyện.

## Fine-tune LLM điều phối trên molab

Notebook [notebooks/llm/finetune_orchestrator_qwen3_5_4b.ipynb](notebooks/llm/finetune_orchestrator_qwen3_5_4b.ipynb) huấn luyện
LoRA cho Qwen3.5-4B trên 3 chế độ ROUTE, CHECK, ANSWER từ `<tài khoản>/dental-orchestrator-sft`, chấm mô hình gốc và
mô hình đã fine-tune trên 4 tập test, rồi (tùy chọn) gộp adapter thành mô hình đầy đủ.

Qwen3.5 xen kẽ attention thường với Gated DeltaNet (attention tuyến tính). Không có kernel riêng, transformers chạy Gated
DeltaNet bằng vòng lặp PyTorch thuần, chậm và tốn VRAM. Ô 1 chọn kernel theo thứ tự:
1. `fla-core` (phần kernel Triton của flash-linear-attention), cài vào thư mục riêng bằng `--no-deps` nên không đổi
   torch/triton đang có và không phải biên dịch; thử lần lượt các bản trong `FLA_VERSIONS`.
2. `torch.compile` hàm tham chiếu của transformers (Inductor sinh kernel Triton), không cần thư viện ngoài.

Mỗi lựa chọn phải qua bài kiểm tra trong tiến trình con: so đầu ra, trạng thái và gradient với hàm tham chiếu của
transformers trên đúng kích thước của Qwen3.5-4B. Kernel lỗi không làm hỏng phiên notebook. Không lựa chọn nào đạt thì
Ô 1 dừng, không tự quay về PyTorch thuần. Tích chập ngắn dùng bản `causal-conv1d` dựng sẵn trên Hugging Face Kernel Hub
(`kernels-community/causal-conv1d`), cũng qua kiểm tra; không đạt thì dùng `conv1d` của PyTorch. Kernel được gắn trực
tiếp vào từng lớp Gated DeltaNet của transformers `5.14.1` (Ô 1 tự cài bản này). Kết quả kiểm tra và kernel đã dùng
được ghi vào `finetune_report.json`.

Ô 4 dừng nếu đáp án ANSWER trên Hugging Face còn trích dẫn `[n]`, tức dữ liệu là bản cũ. Adapter, mô hình gộp và báo cáo
dùng tên `RUN_NAME` ở Ô 2; mỗi lần huấn luyện đặt một tên mới (`...-v3`, `...-v4`). Ô 8 dừng nếu tên đó đã có mô hình
trên Hugging Face, trừ khi đặt `OVERWRITE = True`. Epoch tốt nhất được chọn bằng điểm sinh trên toàn bộ tập dev
(`DEV_GEN_PER_TASK = None`).

Cách chạy: tải notebook lên molab, chọn GPU, chạy từ Ô 1, nhập token Hugging Face (quyền Write) ở Ô 3, bấm nút ở Ô 7.
Sau khi Ô 8 xong, bấm nút ở Ô 9 để gộp adapter. Để đánh giá mô hình mới, đặt trong Ô 2 của
`benchmark_system_molab.ipynb`: `ORCH_MERGED = "<RUN_NAME>-merged"`, `GGUF_REPO_NAME = "<RUN_NAME>-gguf"`. Ô 6 của
notebook đó bỏ qua bước chuyển GGUF khi repo GGUF đã có file, nên mỗi mô hình gộp cần một repo GGUF riêng.

## Đánh giá end-to-end trên molab

[scripts/benchmark_system.py](scripts/benchmark_system.py) chạy trọn luồng của sơ đồ kiến trúc: ROUTE, Tool 1 (tìm kiếm lai
tách ngôn ngữ), Tool 2, CHECK, truy vấn lại, ANSWER. Tool 1 đưa thẳng 3 đoạn đầu của RRF vào CHECK, cùng các đoạn
của Tool 2, và LLM điều phối tự chọn đoạn làm bằng chứng. LLM điều phối chạy bằng Ollama với file GGUF Q4_K_M, giống máy báo cáo; prompt dựng
bằng chat template của tokenizer nên giống hệt lúc fine-tune. Các phần:
- `retrieval`: trên `queries_test.jsonl` của từng nhóm, so sánh BM25, vector gốc / fine-tune, lai (hit@1/3/5/10/20,
  mrr@10).
- `e2e`: toàn bộ `route_test` (510 câu khi `--group all`): đúng nhánh, an toàn, đoạn đúng có tới được CHECK không, luật
  ANSWER, độ trễ từng bước. Ghi thêm `<tên>.judge.jsonl` (câu hỏi, câu trả lời, đoạn bằng chứng) làm đầu vào cho
  LLM-as-a-Judge.
- `components`: LLM điều phối trên 4 tập test SFT.

Cách chạy trên molab:
1. Trong `finetune/`: `python scripts/upload_benchmark_code.py` (đẩy package `dental_rag` và các script lên
   `<tài khoản>/dental-system-eval`; chạy lại mỗi khi sửa code trong `system/` hoặc `scripts/`).
2. Tải [notebooks/eval/benchmark_system_molab.ipynb](notebooks/eval/benchmark_system_molab.ipynb) lên molab, chọn GPU, chạy từ Ô 1,
   nhập token (quyền Write) ở Ô 3, bấm nút ở Ô 5. Chạy thử trước với `QUICK = True` ở Ô 2. Lần đầu Ô 6 cài Ollama,
   chuyển `<tài khoản>/qwen3.5-4b-orchestrator-merged` sang GGUF (script `convert_hf_to_gguf.py` của llama.cpp), lượng tử
   hóa Q4_K_M bằng `llama-quantize` (bản dựng sẵn của llama.cpp) và đẩy file lên `<tài khoản>/qwen3.5-4b-orchestrator-gguf`.
   Mỗi lần chạy, Ô 6 tạo mô hình trong Ollama từ file GGUF và sinh thử vài token trước khi đánh giá.
3. Kết quả nằm ở `runs/<RUN_ID>/` của dataset `dental-system-eval`: `system.json`, `system.judge.jsonl`, `run_info.json`.

So sánh cách gộp của Tool 1 (sắp xếp lại bằng thuật toán, không dùng mô hình):
[scripts/benchmark_fusion.py](scripts/benchmark_fusion.py) so RRF hiện tại với RRF có trọng số, cộng điểm cosine và
BM25 đã chuẩn hóa, và giới hạn số đoạn mỗi bài. Tham số được chọn trên `queries_dev.jsonl` (riêng từng ngôn ngữ), kết
quả báo trên `queries_test.jsonl` kèm khoảng tin cậy 95% so với RRF. Trên molab: chạy Ô 1–4 rồi bấm nút "So sánh cách
gộp Tool 1" ở cuối notebook (không cần Ollama); kết quả ở `runs/<RUN_ID>/fusion.json`. Script dùng lại
`benchmark_system.py`, nên hai file phải nằm cùng thư mục (cùng thư mục `dental_rag` khi chạy ngoài repo).

### Benchmark nhãn liên quan nhiều mức (pooling)

Mỗi câu trong `queries_test.jsonl` được sinh từ một đoạn, và chỉ đoạn đó được tính là đúng. Đoạn khác trả lời được câu
hỏi vẫn bị tính là sai, nên hit@k và MRR ở phần `retrieval` thấp hơn thực tế.
[scripts/benchmark_relevance.py](scripts/benchmark_relevance.py) là benchmark riêng, giữ nguyên câu hỏi, kho đoạn và nhãn
cũ, chỉ thêm file nhãn mới `qrels.jsonl` cho một mẫu câu test (mặc định 10 câu mỗi nhóm mỗi ngôn ngữ, 100 câu).

Phương pháp được chấm: `bm25`, `dense_base`, `dense_ft`, `hybrid_base`, `hybrid_ft` (như phần `retrieval`) và `system`
(ROUTE của LLM điều phối rồi Tool 1 đúng như pipeline: kho 5 nhóm, tách ngôn ngữ, gộp RRF; ROUTE không gọi Tool 1 thì
tính là trượt). Thang điểm mỗi cặp (câu hỏi, đoạn): 0 không liên quan, 1 liên quan một phần, 2 trả lời được câu hỏi.

1. `pool`, trên molab: tải [notebooks/eval/benchmark_relevance_molab.ipynb](notebooks/eval/benchmark_relevance_molab.ipynb), chạy từ
   Ô 1, nhập token ở Ô 3, bấm nút ở Ô 6. Cần file GGUF đã có (tạo bởi `benchmark_system_molab.ipynb`). Kết quả:
   `relevance/<RUN_ID>/relevance_pool.json` của dataset `dental-system-eval`, gồm danh sách xếp hạng tới độ sâu 30 của
   6 phương pháp và nội dung các đoạn. Tải file về
   `../data_pipeline/data/data_final/benchmark_retrieval_pooling/`.
2. `next`, chấm theo lượt: mỗi câu luôn chấm đoạn gốc và 5 đoạn đầu của mọi phương pháp; phương pháp nào chưa gặp đoạn
   điểm 2 thì chấm thêm 5 đoạn kế tiếp, tới độ sâu 30. Mỗi lượt ghi `judge_batch_<n>.jsonl` (không có tên phương pháp,
   không đánh dấu đoạn gốc); nhãn ghi thêm vào `qrels.jsonl`, mỗi dòng `{"qid", "chunk_id", "grade", "judge"}`. Lặp tới
   khi `next` báo đủ nhãn. Khi đó hit@1/3/5/10/20/30 và MRR@10 đúng bằng kết quả khi chấm đủ 30 đoạn của mọi phương pháp.
3. `human`: xuất một mẫu cặp đã chấm (mặc định 200, chia đều hai ngôn ngữ) ra `human_template.csv`. Hai người chấm độc
   lập trên hai bản sao (`human_a.csv`, `human_b.csv`), không xem `qrels.jsonl`.
4. `score`: hit@1/3/5/10/20/30, MRR@10, nDCG@5 theo nhãn mới (strict: điểm 2; lenient: điểm >= 1), cùng chỉ số theo nhãn
   cũ trên cùng mẫu, theo ngôn ngữ và nhóm, khoảng tin cậy 95% của các hiệu (fine-tune - gốc, hệ thống - lai fine-tune),
   p-value của cùng các hiệu đó, và Cohen's kappa. Kết quả ở
   [results/retrieval_pooling/relevance_metrics.json](results/retrieval_pooling/relevance_metrics.json), cùng nhãn
   (`qrels.jsonl`) và danh sách xếp hạng không có nội dung đoạn văn (`relevance_runs.json`).
   - Khoảng tin cậy (`ci_strict`): bootstrap ghép cặp, lấy mẫu lại theo bài (cùng đơn vị với p-value).
   - p-value (`p_strict`): kiểm định hoán vị ghép cặp hai phía, 10.000 lần. Các câu sinh từ cùng một bài được đảo dấu
     chung, vì chúng không độc lập. `p_strict_holm` là p sau hiệu chỉnh Holm trên các cặp phương pháp của cùng một chỉ số.

```powershell
$DATA = "../data_pipeline/data/data_final/benchmark_retrieval_pooling"       # bộ câu, danh sách xếp hạng, nhãn
$RESULTS = "results/retrieval_pooling"                                         # kết quả (có trên git)
python scripts/benchmark_relevance.py next $DATA
python scripts/benchmark_relevance.py human $DATA --n 200
python scripts/benchmark_relevance.py score $DATA --out $RESULTS/relevance_metrics.json `
    --human $DATA/human_a.csv $DATA/human_b.csv
```

Hỏi đáp thử trên molab: [notebooks/eval/chat_demo_molab.ipynb](notebooks/eval/chat_demo_molab.ipynb) tải package `dental_rag` và
`benchmark_system.py` từ `dental-system-eval`, dựng đúng luồng của phần `e2e` (Ollama với file GGUF, Tool 1 trên kho 5 nhóm, Tool 2), rồi mở khung
chat. Mỗi câu trả lời kèm nguồn bằng chứng và chi tiết ROUTE, CHECK, thời gian từng bước; mọi câu hỏi được ghi vào
`benchmark_system_work/chat_log.jsonl`. Nút "Dừng" gỡ mô hình khỏi GPU và tắt Ollama.

Mô hình điều phối và mô hình nhúng được chọn bằng nút trong notebook; danh sách mô hình và tài khoản Hugging Face chứa
chúng khai báo ở Ô cấu hình (`ACCOUNTS`, `ORCHESTRATORS`, `EMBEDDINGS`), mỗi tài khoản một token. Mô hình điều phối đã có
file GGUF (tạo bởi `benchmark_system_molab.ipynb`) chạy bằng Ollama; mô hình chưa có GGUF được nạp thẳng bằng
`transformers` từ repo `<run>-merged` hoặc `<run>-lora`. Mô hình nhúng không phải bge-m3 được mã hóa theo đúng cách của
notebook fine-tune tương ứng (tiền tố, cách lấy vector). Mục "Kết quả chạy thử" liệt kê mọi câu đã hỏi kèm tên mô hình,
cho tải về dạng CSV / JSONL hoặc lưu lên thư mục `chat_runs/` của dataset `dental-system-eval`.

## Đo hiệu năng trên máy báo cáo

[scripts/benchmark_system_laptop.py](scripts/benchmark_system_laptop.py) dùng chung luồng xử lý và cách chấm với
`benchmark_system.py` (cùng package `dental_rag`), chỉ thêm cấu hình cho laptop RTX 4050 6 GB và phần đo tài nguyên: dùng
cùng file GGUF với molab, mỗi lúc một mô hình nhúng trên GPU, nạp LLM trước. Script đo thời
gian khởi động, câu đầu tiên (lạnh), độ trễ từng bước, tốc độ sinh token, VRAM, % GPU, công suất, nhiệt độ, RAM và tỉ lệ
mô hình Ollama nằm trên GPU, trên 60 câu của `route_test` sau 3 câu khởi động. Cách cài và chạy ghi ở đầu file.

## Quy trình

| Bước | Thư mục | Lệnh |
|---|---|---|
| Dựng dữ liệu embedding | `data_pipeline/` | `python -m dental_data.finetune.queries ...`, `python -m dental_data.finetune.embedding_lang_split build/mine --group all` |
| Dựng và tách dữ liệu SFT điều phối | `data_pipeline/` | `python -m dental_data.finetune.orchestrator ...`, `python scripts/split_orchestrator_sft.py` |
| Đưa dữ liệu lên Hugging Face | `finetune/` | `python scripts/upload_finetune_data.py --group all`, `python scripts/upload_orchestrator_data.py` |
| Huấn luyện embedding | molab | `notebooks/emb/finetune_embedding_bge_m3.ipynb` |
| Huấn luyện LLM điều phối | molab | `notebooks/llm/finetune_orchestrator_qwen3_5_4b.ipynb` |
| Chấm end-to-end bằng LLM-as-a-Judge | `finetune/` | `python scripts/benchmark_e2e_judge.py ...` (cách dùng ở đầu file) |
| Lưu kết quả lần chạy embedding | `finetune/` | `python scripts/save_finetune_run.py --run <tên> --group <nhóm>` |
| Nạp vector đã fine-tune vào PostgreSQL | `data_pipeline/` | `python -m dental_data.finetune.load_db ...` |
| Đo mô hình điều phối | máy có GPU và Ollama | `python scripts/benchmark_orchestrator_models.py` |
| Đánh giá end-to-end | `finetune/`, rồi molab | `python scripts/upload_benchmark_code.py`, rồi `notebooks/eval/benchmark_system_molab.ipynb` |
| Đo hiệu năng | máy báo cáo, Ollama | `python scripts/benchmark_system_laptop.py` |
