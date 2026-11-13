"""
Đo hiệu năng hệ thống Agentic RAG nha khoa trên máy báo cáo (laptop RTX 4050 6 GB, Windows), ghi kết quả ra một file
JSON. Dùng chung luồng xử lý với benchmark_system.py (bản chạy trên molab): cả hai lấy code của hệ thống từ package
system/dental_rag. File này chỉ thêm cấu hình mặc định cho GPU 6 GB và phần đo tài nguyên:
    - LLM điều phối chạy bằng Ollama, file GGUF Q4_K_M (do notebooks/eval/benchmark_system_molab.ipynb tạo, tải từ Hugging
      Face); mỗi lúc chỉ một mô hình nhúng nằm trên GPU (đổi nhóm bệnh thì nạp lại).
    - Thứ tự nạp: LLM trước (để Ollama đặt trọn mô hình lên GPU), rồi mô hình nhúng nạp khi cần.
    - Đo: thời gian khởi động từng thành phần; câu đầu tiên (lạnh) tách khỏi các câu sau; độ trễ từng bước (ROUTE,
      Tool 1, Tool 2, CHECK, ANSWER, nạp mô hình nhúng), thời gian tới token đầu, tốc độ đọc prompt và sinh
      token; VRAM, % GPU, công suất, nhiệt độ (nvidia-smi), RAM của tiến trình và của Ollama (psutil); tỉ lệ mô hình
      Ollama nằm trên GPU.
Mặc định chạy phần e2e trên PERF_N câu của route_test (chia đều theo loại câu), sau WARMUP câu khởi động không tính.
Kết quả đúng / sai của các câu này vẫn được ghi, nhưng con số độ chính xác dùng cho báo cáo lấy từ lần chạy đủ trên molab.

Luồng của hệ thống (giống sơ đồ):
    (1) ROUTE   LLM điều phối: an toàn, phạm vi, nhóm bệnh, công cụ, truy vấn viết lại (vi + en). Luật dự phòng
                (từ khóa cấp cứu) chỉ nâng mức an toàn lên "emergency", không bao giờ hạ.
    (2a) Tool 1 tìm kiếm lai trên kho của từng nhóm bệnh, tách theo ngôn ngữ: query_vi tìm trên đoạn tiếng Việt,
                query_en tìm trên đoạn tiếng Anh; mỗi ngôn ngữ một danh sách vector (mô hình nhúng fine-tune của nhóm)
                và một danh sách BM25, gộp bằng Reciprocal Rank Fusion (RRF). Tìm vector chính xác bằng numpy (cùng
                kết quả với pgvector khi quét toàn bộ). Trả --final-k đoạn đầu của RRF (mặc định 3, như dữ liệu
                CHECK khi fine-tune).
    (2b) Tool 2 API y khoa mở theo chuỗi nguồn: openFDA (qua RxNorm) -> DailyMed -> MedlinePlus Connect cho câu về
                thuốc; PubMed -> Europe PMC cho câu về hiệu quả; MedlinePlus -> StatPearls cho câu ngoài 5 nhóm. Vòng
                truy vấn lại đổi sang nguồn chưa dùng. --tool2-mode basic: chỉ 3 nguồn cũ. Cần đồng bộ với
                data_pipeline/dental_data/finetune/orchestrator/tool2.py.
    Đúng sơ đồ docs/agentic_rag_architecture.png: đoạn của Tool 1 và Tool 2 vào thẳng CHECK, LLM điều phối tự
                chọn đoạn làm bằng chứng (không có mô hình reranker).
    (3) CHECK   LLM điều phối chấm mức đủ bằng chứng; chưa đủ thì truy vấn lại theo `retry` (tối đa 1 lần).
                LLM điều phối mặc định chạy bằng Ollama (file GGUF, kernel llama.cpp), như hệ thống chạy thật; prompt
                dựng bằng chat template của tokenizer (thinking tắt) và gửi ở chế độ raw, giống hệt lúc fine-tune.
                --llm-backend transformers chạy trọng số gốc bằng PyTorch (chậm nếu thiếu flash-linear-attention).
    (4) ANSWER  LLM điều phối viết câu trả lời từ các đoạn làm bằng chứng, rồi kiểm tra an toàn theo luật.

--group chọn một nhóm bệnh hoặc `all` (mặc định: cả 5 nhóm; trên GPU 6 GB mỗi lúc chỉ giữ một mô hình nhúng, đổi nhóm
thì nạp lại và thời gian nạp được tính riêng). Các phần:
    retrieval   (theo nhóm) trên queries_test.jsonl của mô hình nhúng (câu hỏi chưa dùng để huấn luyện hay chọn mô
                hình), mỗi câu chỉ tìm trong kho cùng ngôn ngữ, giống notebook fine-tune embedding. Phương pháp: BM25,
                vector bge-m3 gốc / fine-tune, lai (vector + BM25). Chỉ số hit@1/3/5/10/20, MRR@10,
                theo ngôn ngữ.
    e2e         (theo nhóm) chạy trọn luồng trên các câu của route_test thuộc nhóm (nhãn đúng có nhóm, hoặc câu gốc
                sinh từ nhóm; với `all` là toàn bộ route_test): kết quả cuối có đúng nhánh không (trả lời / từ chối
                an toàn / hỏi lại), có tìm được đoạn đúng không, CHECK, truy vấn lại, luật ANSWER, độ trễ từng bước.
                Ghi thêm <tên kết quả>.judge.jsonl: mỗi câu đã trả lời gồm câu hỏi, câu trả lời và các đoạn bằng chứng,
                là đầu vào cho bước chấm bằng LLM (LLM-as-a-Judge).
    components  (không theo nhóm) LLM điều phối trên 4 tập test SFT (route, safety, check, answer), cùng cách chấm
                với notebook fine-tune; thêm độ trễ và tốc độ sinh trên máy này.

Mô hình và dữ liệu trên Hugging Face, ở hai tài khoản (cấu hình ở đầu file):
    tài khoản embedding (EMBED_HF_USER)
        <EMBED_HF_USER>/bge-m3-ft-<nhóm>           5 mô hình nhúng fine-tune
        <EMBED_HF_USER>/dental-embedding-finetune  dataset: chunk, câu hỏi, vector chunk của bản fine-tune
    tài khoản điều phối (ORCH_HF_USER)
        <ORCH_HF_USER>/<ORCH_MODEL_NAME>           mô hình điều phối: adapter LoRA (tự gộp vào mô hình gốc ghi trong
                                                   adapter_config.json) hoặc mô hình đầy đủ; đổi bằng --orchestrator
        <ORCH_HF_USER>/dental-orchestrator-sft     dataset: tập test của LLM điều phối (system prompt lấy từ đây)
    công khai
        BAAI/bge-m3                                mô hình nhúng gốc, làm mốc so sánh (bỏ bằng --skip-base-embed)

Cài đặt (laptop Windows, PowerShell, trong thư mục finetune/):
    py -3.13 -m venv .venv-bench; .\\.venv-bench\\Scripts\\Activate.ps1
    pip install torch --index-url https://download.pytorch.org/whl/cu128
    pip install -U transformers huggingface_hub numpy requests psutil
    Ollama cho Windows (https://ollama.com), đang chạy (biểu tượng ở khay hệ thống, hoặc `ollama serve`).
    Lần chạy đầu script tự tải file GGUF (GGUF_REPO / GGUF_FILE) và `ollama create` mô hình OLLAMA_MODEL.
    Nên tắt các ứng dụng khác dùng GPU (trình duyệt, game) và cắm sạc, để chế độ nguồn ở Hiệu năng cao: laptop chạy pin
    giảm xung GPU, số liệu sẽ thấp hơn thực tế.

Token Hugging Face loại Read (repo riêng tư): đặt biến môi trường HF_TOKEN (không commit token):
    $env:HF_TOKEN = "hf_..."

Cách chạy:
    python scripts/benchmark_system_laptop.py --quick                 # chạy thử 8 câu, kiểm tra cài đặt
    python scripts/benchmark_system_laptop.py                         # e2e trên PERF_N câu (cả 5 nhóm)
                                                                      #   -> benchmark_laptop_all_<thời gian>.json
    python scripts/benchmark_system_laptop.py --e2e-n 0               # toàn bộ 510 câu của route_test
    python scripts/benchmark_system_laptop.py --e2e-embed-device cpu  # mô hình nhúng trên CPU, khi thiếu VRAM
    python scripts/benchmark_system_laptop.py --chat                  # hỏi thử trên terminal

Dữ liệu, mô hình đã tải và cache Tool 2 nằm trong --work-dir (mặc định ./benchmark_laptop_work); chạy lại không tải lại.
File JSON được ghi lại sau mỗi phần, nên dừng giữa chừng vẫn giữ kết quả các phần đã xong.
"""
import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # benchmark_system.py nằm cùng thư mục
# luồng xử lý, phần chấm điểm và các hàm tiện ích: dùng chung với bản molab
from benchmark_system import *  # noqa: E402,F401,F403

# ---------------------------------------------------------------- cấu hình của máy báo cáo

ORCH_HF_USER = "liamnguci11"    # tài khoản chứa mô hình điều phối + dataset dental-orchestrator-sft
ORCH_MODEL_NAME = "qwen3.5-4b-orchestrator-merged"  # chỉ lấy tokenizer (LLM chạy bằng Ollama)
GGUF_REPO = f"{ORCH_HF_USER}/qwen3.5-4b-orchestrator-gguf"  # do notebooks/eval/benchmark_system_molab.ipynb tạo
GGUF_FILE = "orchestrator-q4_k_m.gguf"
OLLAMA_MODEL = "dental-orchestrator"
PERF_N = 60          # số câu đo hiệu năng (chia đều theo loại câu của route_test)
WARMUP = 3           # số câu khởi động trước khi đo (không tính)
QUICK = {"retrieval_n": 60, "component_n": 20, "e2e_n": 8}


# ---------------------------------------------------------------- đo tài nguyên

def _num(v: str) -> float | None:
    try:
        return float(v.strip())
    except ValueError:
        return None


def gpu_query(fields: str) -> list[str] | None:
    import shutil
    import subprocess
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    return [v.strip() for v in out[0].split(",")] if out else None  # GPU đầu tiên


class ResourceMonitor:
    """Lấy mẫu nvidia-smi (VRAM cả máy, % GPU, công suất, nhiệt độ, xung nhân) và RAM (cả máy, tiến trình này, các
    tiến trình Ollama) theo chu kỳ ở luồng nền. Mỗi mẫu gắn nhãn giai đoạn hiện tại (startup, warmup, e2e...)."""
    FIELDS = "memory.used,memory.total,utilization.gpu,power.draw,temperature.gpu,clocks.sm"
    KEYS = ["vram_used_mb", "vram_total_mb", "gpu_util_pct", "power_w", "temp_c", "sm_clock_mhz"]

    def __init__(self, interval: float = 0.5):
        import threading
        self.interval, self.samples, self.stage = interval, [], "idle"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        try:
            import psutil
            self.psutil, self.proc = psutil, psutil.Process()
        except ImportError:
            self.psutil = self.proc = None
        self._ollama, self._ollama_at = [], 0.0
        self.baseline = self.sample()

    def _ollama_procs(self) -> list:
        """Tiến trình Ollama (server và runner); duyệt toàn bộ tiến trình chậm trên Windows nên chỉ làm lại sau 10 s."""
        if time.time() - self._ollama_at > 10:
            self._ollama = [p for p in self.psutil.process_iter(["name"])
                            if (p.info["name"] or "").lower().startswith("ollama")]
            self._ollama_at = time.time()
        return self._ollama

    def sample(self) -> dict:
        s = {"stage": self.stage, "t": time.time()}
        vals = gpu_query(self.FIELDS)
        if vals:
            s.update(zip(self.KEYS, [_num(v) for v in vals]))
        if self.psutil:
            ollama = 0
            for p in self._ollama_procs():
                try:
                    ollama += p.memory_info().rss
                except (self.psutil.NoSuchProcess, self.psutil.AccessDenied):
                    self._ollama_at = 0.0  # tiến trình đã thoát (runner nạp lại): tìm lại ở lần sau
            s.update(ram_used_mb=self.psutil.virtual_memory().used / 2**20,
                     proc_rss_mb=self.proc.memory_info().rss / 2**20, ollama_rss_mb=ollama / 2**20)
        return s

    def _run(self):
        while not self._stop.is_set():
            self.samples.append(self.sample())
            self._stop.wait(self.interval)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=10)

    @staticmethod
    def _summary(samples: list[dict], baseline: dict) -> dict:
        def col(k):
            return [s[k] for s in samples if s.get(k) is not None]

        out = {"samples": len(samples)}
        if col("vram_used_mb"):
            out.update(vram_total_mb=col("vram_total_mb")[0], vram_peak_mb=max(col("vram_used_mb")),
                       vram_mean_mb=round(statistics.mean(col("vram_used_mb"))),
                       vram_peak_over_baseline_mb=round(max(col("vram_used_mb")) - (baseline.get("vram_used_mb") or 0)),
                       gpu_util_mean_pct=round(statistics.mean(col("gpu_util_pct")), 1),
                       gpu_util_p95_pct=sorted(col("gpu_util_pct"))[int(len(col("gpu_util_pct")) * 0.95)])
            if col("power_w"):
                out.update(power_mean_w=round(statistics.mean(col("power_w")), 1), power_peak_w=max(col("power_w")))
            if col("temp_c"):
                out.update(temp_peak_c=max(col("temp_c")))
            if col("sm_clock_mhz"):
                out.update(sm_clock_mean_mhz=round(statistics.mean(col("sm_clock_mhz"))))
        if col("ram_used_mb"):
            out.update(ram_peak_over_baseline_mb=round(max(col("ram_used_mb")) - (baseline.get("ram_used_mb") or 0)),
                       proc_rss_peak_mb=round(max(col("proc_rss_mb"))),
                       ollama_rss_peak_mb=round(max(col("ollama_rss_mb"))))
        return out

    def summary(self) -> dict:
        stages = list(dict.fromkeys(s["stage"] for s in self.samples))
        return {"interval_s": self.interval,
                "baseline": {k: round(v) for k, v in self.baseline.items() if isinstance(v, float) and k != "t"},
                "all": self._summary(self.samples, self.baseline),
                **{st: self._summary([s for s in self.samples if s["stage"] == st], self.baseline) for st in stages}}


WARMUP_QUESTIONS = [  # không có trong route_test; mỗi câu chạm một nhóm khác nhau để nạp mô hình nhúng
    "Vì sao răng bị ê buốt khi uống nước lạnh?",
    "Lợi bị sưng đỏ, chảy máu khi đánh răng thì chăm sóc tại nhà thế nào?",
    "Hôi miệng kéo dài có phải do sâu răng không?",
    "Viêm quanh răng có chữa khỏi được không?",
    "Trẻ em bị sâu răng sữa có cần trám không?",
]


# ---------------------------------------------------------------- chạy

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Đo hiệu năng hệ thống Agentic RAG nha khoa trên máy báo cáo, ghi file JSON")
    ap.add_argument("--orchestrator", help="repo mô hình điều phối, LoRA hoặc đầy đủ "
                                           "(mặc định <ORCH_HF_USER>/<ORCH_MODEL_NAME>)")
    ap.add_argument("--sft-data", help="dataset tập test của LLM điều phối (mặc định <ORCH_HF_USER>/"
                                       f"{SFT_DATA_NAME})")
    ap.add_argument("--group", choices=DISEASE_GROUPS + ["all"], default="all",
                    help="nhóm bệnh của lần chạy, hoặc all (mặc định) cho cả 5 nhóm")
    ap.add_argument("--final-k", type=int, default=FINAL_K,
                    help=f"số đoạn đưa vào CHECK (mặc định {FINAL_K}, như dữ liệu CHECK khi fine-tune; thử 5 để so)")
    ap.add_argument("--tool2-mode", choices=list(TOOL2_CHAINS), default="extended",
                    help="extended: thêm DailyMed, MedlinePlus Connect, StatPearls, Europe PMC; basic: chỉ openFDA, "
                         "PubMed, MedlinePlus như bản cũ (để so sánh)")
    ap.add_argument("--phases", default="e2e",
                    help="các phần cần chạy, cách nhau bởi dấu phẩy: retrieval, e2e (theo nhóm), components (không "
                         "theo nhóm, chạy riêng một lần)")
    ap.add_argument("--quick", action="store_true", help=f"chạy thử với ít mẫu: {QUICK}")
    ap.add_argument("--retrieval-n", type=int, default=0, help="số câu hỏi test của nhóm (0 = tất cả)")
    ap.add_argument("--component-n", type=int, default=0, help="số mẫu mỗi tập test của LLM điều phối (0 = tất cả)")
    ap.add_argument("--e2e-n", type=int, default=PERF_N,
                    help=f"số câu hỏi chạy trọn luồng, chia đều theo loại câu (mặc định {PERF_N}; 0 = tất cả)")
    ap.add_argument("--warmup", type=int, default=WARMUP,
                    help=f"số câu khởi động trước khi đo, không tính (mặc định {WARMUP}, tối đa "
                         f"{len(WARMUP_QUESTIONS)})")
    ap.add_argument("--monitor-interval", type=float, default=0.5, help="chu kỳ lấy mẫu nvidia-smi / RAM (giây)")
    ap.add_argument("--device", default="cuda", help="thiết bị cho LLM và cho mô hình nhúng ở phần retrieval")
    ap.add_argument("--embed-keep", type=int, default=1,
                    help="số mô hình nhúng giữ trong bộ nhớ khi chạy e2e / chat (1 = mỗi lúc một mô hình; 2 trở lên "
                         "nhanh hơn khi đổi nhóm nhưng tốn thêm ~2,3 GB RAM mỗi mô hình)")
    ap.add_argument("--e2e-embed-device", default="cuda",
                    help="thiết bị của mô hình nhúng khi chạy cùng LLM (mặc định cuda; cpu nếu thiếu VRAM)")
    ap.add_argument("--llm-backend", choices=["ollama", "transformers"], default="ollama",
                    help="chạy LLM điều phối bằng Ollama (GGUF, mặc định; nhanh, giống hệ thống thật) hoặc transformers "
                         "(trọng số gốc; chậm nếu thiếu kernel flash-linear-attention)")
    ap.add_argument("--ollama-model", default=OLLAMA_MODEL, help="tên mô hình trong Ollama")
    ap.add_argument("--ollama-url", default=OLLAMA_URL)
    ap.add_argument("--gguf-repo", default=GGUF_REPO,
                    help="repo Hugging Face chứa file GGUF, để tự `ollama create` khi Ollama chưa có mô hình")
    ap.add_argument("--gguf-file", default=GGUF_FILE, help="tên file GGUF trong --gguf-repo")
    ap.add_argument("--num-ctx", type=int, default=NUM_CTX, help="độ dài ngữ cảnh của Ollama")
    ap.add_argument("--no-format", action="store_true", help="Ollama: không ép JSON schema cho ROUTE, CHECK")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none",
                    help="transformers: lượng tử hóa mô hình điều phối (cần bitsandbytes), khi bf16 không vừa VRAM")
    ap.add_argument("--skip-base-embed", action="store_true", help="không chấm bge-m3 gốc ở phần retrieval")
    ap.add_argument("--no-tool2", action="store_true", help="không gọi API y khoa (máy không có mạng)")
    ap.add_argument("--chat", action="store_true", help="bỏ qua đánh giá, mở phiên hỏi đáp trên terminal")
    ap.add_argument("--work-dir", type=Path, default=Path("benchmark_laptop_work"))
    ap.add_argument("--out", type=Path, help="file JSON kết quả (mặc định benchmark_laptop_<nhóm>_<thời gian>.json)")
    ap.add_argument("--embed-token", help="token của tài khoản embedding (mặc định EMBED_HF_TOKEN)")
    ap.add_argument("--orch-token", help="token của tài khoản điều phối (mặc định ORCH_HF_TOKEN)")
    args = ap.parse_args()
    if args.quick:
        args.retrieval_n = args.retrieval_n or QUICK["retrieval_n"]
        args.component_n = args.component_n or QUICK["component_n"]
        args.e2e_n = QUICK["e2e_n"]
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    if unknown := set(phases) - {"retrieval", "components", "e2e"}:
        raise SystemExit(f"phần không hợp lệ: {unknown}")
    by_group = args.chat or bool({"retrieval", "e2e"} & set(phases))
    if by_group and not args.group:
        raise SystemExit(f"chọn nhóm bệnh cho lần chạy: --group <{' | '.join(DISEASE_GROUPS)}>")
    need_orchestrator = args.chat or bool({"components", "e2e"} & set(phases))

    if need_orchestrator and not ORCH_HF_USER and not (args.orchestrator and args.sft_data):
        raise SystemExit("chưa có tài khoản của mô hình điều phối: điền ORCH_HF_USER ở đầu file, hoặc truyền "
                         "--orchestrator <tài khoản>/<repo> và --sft-data <tài khoản>/" + SFT_DATA_NAME)
    args.orchestrator = args.orchestrator or f"{ORCH_HF_USER}/{ORCH_MODEL_NAME}"
    args.sft_data = args.sft_data or f"{ORCH_HF_USER}/{SFT_DATA_NAME}"
    embed_token = args.embed_token or EMBED_HF_TOKEN or os.getenv("EMBED_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    orch_token = args.orch_token or ORCH_HF_TOKEN or os.getenv("ORCH_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    groups = (DISEASE_GROUPS if args.group == "all" else [args.group]) if by_group else []
    assets = Assets(args.work_dir.resolve(), embed_token, orch_token, args.orchestrator, args.sft_data,
                    groups=groups, need_orchestrator=need_orchestrator,
                    need_base="retrieval" in phases and not args.skip_base_embed and not args.chat,
                    tokenizer_only=args.llm_backend == "ollama")
    assets.download()
    torch = torch_mod()
    if args.device == "cuda" and not torch.cuda.is_available():
        raise SystemExit("không thấy GPU CUDA: kiểm tra driver và bản torch (cần bản có CUDA), hoặc chạy --device cpu")
    tool1_k = args.final_k

    if args.chat:
        retriever = Retriever(assets, args.e2e_embed_device, top_k=tool1_k, keep=args.embed_keep)
        log(f"chuẩn bị chỉ mục nhóm {', '.join(groups)} (chỉ tìm Tool 1 trong các nhóm này)")
        retriever.prepare(args.device)
        llm = make_llm(args, assets)
        tool2 = None if args.no_tool2 else Tool2(assets.work / "tool2_cache", args.tool2_mode)
        chat_loop(Pipeline(llm, retriever, tool2, system_prompts(assets), final_k=args.final_k))
        return

    name = args.group if by_group else "components"
    out = args.out or Path(f"benchmark_laptop_{name}_{datetime.now():%Y%m%d_%H%M%S}.json")
    report = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "machine": machine_info(),
        "config": {"group": args.group if by_group else None, "embed_hf_user": EMBED_HF_USER,
                   "orchestrator": args.orchestrator if need_orchestrator else None,
                   "sft_data": args.sft_data if need_orchestrator else None, "phases": phases, "quick": args.quick,
                   "retrieval_n": args.retrieval_n, "component_n": args.component_n, "e2e_n": args.e2e_n,
                   "device": args.device, "e2e_embed_device": args.e2e_embed_device,
                   "llm_backend": args.llm_backend,
                   "ollama_model": args.ollama_model if args.llm_backend == "ollama" else None,
                   "gguf": f"{args.gguf_repo}/{args.gguf_file}" if args.gguf_repo else None,
                   "num_ctx": args.num_ctx if args.llm_backend == "ollama" else None,
                   "json_format": args.llm_backend == "ollama" and not args.no_format,
                   "quant": args.quant if args.llm_backend == "transformers" else None,
                   "tool2": not args.no_tool2, "tool2_mode": args.tool2_mode,
                   "tool2_chains": TOOL2_CHAINS[args.tool2_mode],
                   "candidates": CANDIDATES, "rrf_k": RRF_K, "tool1_top_k": tool1_k,
                   "reranker": None, "final_k": args.final_k,
                   "embed_keep": args.embed_keep,
                   "tool1_lang_split": True, "max_retry": MAX_RETRY, "max_tokens": MAX_TOKENS,
                   "decoding": "greedy, thinking off"},
        "revisions": assets.revisions,
    }
    gpu = gpu_query("name,driver_version,power.limit")
    report["machine"]["nvidia_smi"] = dict(zip(["name", "driver", "power_limit_w"], gpu)) if gpu else None
    report["config"].update(warmup=args.warmup, monitor_interval_s=args.monitor_interval)
    log(f"máy: {report['machine'].get('gpu')} ({report['machine'].get('gpu_vram_gb')} GB), ghi kết quả vào {out}")
    write_report(out, report)
    started = time.perf_counter()
    monitor = ResourceMonitor(args.monitor_interval).start()

    if "retrieval" in phases:
        monitor.stage = "retrieval"
        t0 = time.perf_counter()
        report["retrieval"] = eval_retrieval(assets, args)
        report["retrieval"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
        write_report(out, report)

    if {"components", "e2e"} & set(phases):
        # khởi động: chỉ mục (CPU) -> LLM trên Ollama (nạp trước để Ollama đặt trọn mô hình lên GPU);
        # mô hình nhúng nạp khi câu đầu tiên cần tới nhóm đó (tính vào embed_load của câu)
        monitor.stage = "startup"
        startup, t_start = {}, time.perf_counter()
        retriever = None
        if "e2e" in phases:
            t0 = time.perf_counter()
            retriever = Retriever(assets, args.e2e_embed_device, top_k=tool1_k, keep=args.embed_keep)
            log(f"[e2e] chuẩn bị chỉ mục nhóm {', '.join(groups)} (vector chunk + BM25) trước khi nạp LLM")
            retriever.prepare(args.device)
            startup["index_s"] = round(time.perf_counter() - t0, 2)
        vram_reset()
        t0 = time.perf_counter()
        llm = make_llm(args, assets)
        startup["llm_load_s"] = round(time.perf_counter() - t0, 2)
        report["orchestrator"] = {"base_model": llm.base_model, "adapter": llm.adapter,
                                  "load_s": startup["llm_load_s"], "vram_after_load_gb": vram_peak_gb(),
                                  **({"ollama": llm.info} if args.llm_backend == "ollama" else {})}
        startup["total_s"] = round(time.perf_counter() - t_start, 2)
        report["startup"] = startup
        log(f"khởi động: {startup}")
        write_report(out, report)
        if "components" in phases:
            monitor.stage = "components"
            t0 = time.perf_counter()
            report["components"] = eval_components(assets, llm, args)
            report["components"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
            write_report(out, report)
        if "e2e" in phases:
            tool2 = None if args.no_tool2 else Tool2(assets.work / "tool2_cache", args.tool2_mode)
            pipeline = Pipeline(llm, retriever, tool2, system_prompts(assets), final_k=args.final_k)
            monitor.stage = "warmup"
            warm = []
            for q in WARMUP_QUESTIONS[:args.warmup]:
                _, _, trace = pipeline.run(q)
                warm.append({"question": q, "outcome": trace["outcome"], "timing": trace["timing"],
                             "llm_calls": trace["llm_calls"]})
                log(f"  khởi động: {trace['timing'].get('total')} s ({trace['outcome']})")
            report["warmup"] = {"n": len(warm), "first_question_cold": warm[0] if warm else None, "items": warm}
            monitor.stage = "e2e"
            t0 = time.perf_counter()
            report["e2e"] = eval_e2e(assets, pipeline, args)
            if hasattr(llm, "client"):
                report["e2e"]["ollama_ps_end"] = llm.client.ps(llm.model)
            judge_path = out.with_suffix(".judge.jsonl")
            with open(judge_path, "w", encoding="utf-8") as f:
                for rec in judge_records(report["e2e"]["items"]):
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            report["e2e"]["judge_file"] = judge_path.name
            log(f"[e2e] dữ liệu cho LLM-as-a-Judge: {judge_path}")
            report["e2e"]["embedding_models"] = {g: retriever.model_for(g) for g in retriever.groups}
            report["e2e"]["embedding_loads"] = {"count": len(retriever.loads), "keep_in_memory": retriever.keep,
                                                "seconds": latency([x["seconds"] for x in retriever.loads])}
            report["e2e"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
            write_report(out, report)

    monitor.stop()
    report["resources"] = monitor.summary()
    report["minutes"] = round((time.perf_counter() - started) / 60, 1)
    write_report(out, report)
    log(f"xong sau {report['minutes']} phút: {out}")
    res = report["resources"].get("e2e") or report["resources"]["all"]
    log(f"tài nguyên: VRAM đỉnh {res.get('vram_peak_mb')} / {res.get('vram_total_mb')} MB, GPU trung bình "
        f"{res.get('gpu_util_mean_pct')}%, công suất trung bình {res.get('power_mean_w')} W, nhiệt độ đỉnh "
        f"{res.get('temp_peak_c')} °C, Ollama trên GPU "
        f"{report.get('e2e', {}).get('ollama_ps_end', {}).get('gpu_offload_pct')}%")
    if "e2e" in report:
        lat = report["e2e"]["summary"].get("latency", {})
        log("độ trễ p50 / p95 (s): " + ", ".join(f"{k} {v.get('p50_s')}/{v.get('p95_s')}" for k, v in lat.items()))
    if "retrieval" in report:
        log(f"retrieval {args.group} (MRR@10): " + ", ".join(
            f"{m}={v['mrr@10']}" for m, v in report["retrieval"]["macro_avg"].items()))
    if "components" in report:
        log("components: " + ", ".join(f"{t}={report['components'][t]['metrics']['score']}"
                                         for t in ("route", "check", "answer")))
    if "e2e" in report:
        s = report["e2e"]["summary"]
        log(f"e2e: đúng nhánh {s.get('outcome_ok')}, đoạn đúng tìm được "
            f"{s.get('gold_chunk', {}).get('in_any_round')}, tổng thời gian p50 "
            f"{s.get('latency', {}).get('total', {}).get('p50_s')} s, lỗi {s.get('crashed')} câu")
        t2 = s.get("tool2") or {}
        if t2.get("calls"):
            log(f"tool2 ({t2['mode']}): {t2['calls']} lần gọi, cho đoạn {t2['gave_passages']}, lỗi "
                f"{t2['source_errors'] or 0}, được chọn làm bằng chứng {t2['evidence_by_source']}")


if __name__ == "__main__":
    main()
