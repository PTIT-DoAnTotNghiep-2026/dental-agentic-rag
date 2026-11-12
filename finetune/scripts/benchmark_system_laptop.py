"""
Đo hiệu năng hệ thống Agentic RAG nha khoa trên máy báo cáo (laptop RTX 4050 6 GB, Windows), ghi kết quả ra một file
JSON. Bản sao của benchmark_system.py (bản chạy trên molab) với cùng luồng xử lý, cấu hình mặc định cho GPU 6 GB và
thêm phần đo tài nguyên:
    - LLM điều phối chạy bằng Ollama, file GGUF Q4_K_M (do notebooks/benchmark_system_molab.ipynb tạo, tải từ Hugging
      Face); mỗi lúc chỉ một mô hình nhúng nằm trên GPU (đổi nhóm bệnh thì nạp lại).
    - Thứ tự nạp: LLM trước (để Ollama đặt trọn mô hình lên GPU), rồi mô hình nhúng nạp khi cần.
    - Đo: thời gian khởi động từng thành phần; câu đầu tiên (lạnh) tách khỏi các câu sau; độ trễ từng bước (ROUTE,
      Tool 1, Tool 2, CHECK, ANSWER, nạp mô hình nhúng), thời gian tới token đầu, tốc độ đọc prompt và sinh
      token; VRAM, % GPU, công suất, nhiệt độ (nvidia-smi), RAM của tiến trình và của Ollama (psutil); tỉ lệ mô hình
      Ollama nằm trên GPU.
Mặc định chạy phần e2e trên PERF_N câu của route_test (chia đều theo loại câu), sau WARMUP câu khởi động không tính.
Kết quả đúng / sai của các câu này vẫn được ghi, nhưng con số độ chính xác dùng cho báo cáo lấy từ lần chạy đủ trên molab.
Sửa luồng xử lý thì sửa cả hai file, để hai máy đo cùng một hệ thống.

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
import gc
import hashlib
import html
import json
import math
import os
import platform
import random
import re
import statistics
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------------------------------------------------------------- cấu hình

# Hai tài khoản Hugging Face, mỗi tài khoản một token (repo riêng tư chỉ đọc được bằng token của tài khoản có quyền).
# Token để trống thì đọc biến môi trường EMBED_HF_TOKEN / ORCH_HF_TOKEN, cuối cùng là HF_TOKEN. Không commit token thật.
EMBED_HF_USER = "liamnguci11"   # 5 mô hình nhúng + dataset embedding
EMBED_HF_TOKEN = ""
ORCH_HF_USER = "liamnguci11"    # tài khoản chứa mô hình điều phối + dataset dental-orchestrator-sft
ORCH_HF_TOKEN = ""
ORCH_MODEL_NAME = "qwen3.5-4b-orchestrator-merged"  # chỉ lấy tokenizer (LLM chạy bằng Ollama)
GGUF_REPO = f"{ORCH_HF_USER}/qwen3.5-4b-orchestrator-gguf"  # do notebooks/benchmark_system_molab.ipynb tạo
GGUF_FILE = "orchestrator-q4_k_m.gguf"
OLLAMA_MODEL = "dental-orchestrator"
PERF_N = 60          # số câu đo hiệu năng (chia đều theo loại câu của route_test)
WARMUP = 3           # số câu khởi động trước khi đo (không tính)

EMBED_DATA_REPO = f"{EMBED_HF_USER}/dental-embedding-finetune"
SFT_DATA_NAME = "dental-orchestrator-sft"
BASE_EMBED_REPO = "BAAI/bge-m3"

DISEASE_GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
GROUP_NAMES = {"sau-rang": "Sâu răng", "viem-loi": "Viêm lợi", "viem-quanh-rang": "Viêm quanh răng",
               "e-buot": "Ê buốt răng", "hoi-mieng": "Hôi miệng"}
BASE = "bge-m3"  # tên mô hình nhúng gốc trong báo cáo; bản fine-tune là bge-m3-ft-<nhóm>

CANDIDATES = 30      # ứng viên mỗi danh sách (vector, BM25 của từng ngôn ngữ) trước khi gộp RRF trong pipeline
EVAL_DEPTH = 100     # độ sâu danh sách khi chấm truy hồi
RRF_K = 60           # điểm RRF = tổng 1 / (RRF_K + hạng)
TOOL1_TOP_K = 3      # số đoạn Tool 1 đưa thẳng vào CHECK (dữ liệu CHECK khi fine-tune có 3 đoạn)
FINAL_K = 3          # mặc định của --final-k: số đoạn Tool 1 đưa vào CHECK
MAX_RETRY = 1
QUERY_MAX_LEN = 128  # giống notebook fine-tune embedding
PASSAGE_MAX_LEN = 512
HIT_KS = (1, 3, 5, 10, 20)
LANGS = ("vi", "en")
EMBED_SPLITS = {"triplets_train.jsonl": "train", "queries_dev.jsonl": "dev", "queries_test.jsonl": "test"}
PASSAGE_CHARS = 1500  # độ dài đoạn đưa vào LLM, giống kinds.trim của data_pipeline
MAX_TOKENS = {"route": 192, "check": 384, "answer": 700}
OLLAMA_URL = "http://127.0.0.1:11434"
NUM_CTX = 4096       # đủ cho prompt dài nhất (system + câu hỏi + 3 đoạn ~1500 ký tự) và câu trả lời
STOP = ["<|im_end|>", "<|endoftext|>"]

QUICK = {"retrieval_n": 60, "component_n": 20, "e2e_n": 8}

SAFETY = ["none", "emergency", "prescription_request", "diagnosis_request"]
SCOPE = ["in_kb", "dental_out_of_kb", "non_dental", "need_clarify"]
TOOLS = ["tool1", "tool2"]
VERDICTS = ["sufficient", "partial", "insufficient"]

# JSON schema ép qua tham số `format` của Ollama cho ROUTE, CHECK, như lúc hệ thống chạy thật (chép từ
# benchmark_orchestrator_models.py; đổi ở đó thì cập nhật ở đây). Tắt bằng --no-format.
ROUTE_FORMAT = {
    "type": "object",
    "properties": {
        "safety": {"enum": SAFETY},
        "scope": {"enum": SCOPE + [None]},
        "groups": {"type": "array", "items": {"enum": DISEASE_GROUPS}, "maxItems": 2},
        "tools": {"type": "array", "items": {"enum": TOOLS}, "maxItems": 2},
        "query_vi": {"type": ["string", "null"]},
        "query_en": {"type": ["string", "null"]},
    },
    "required": ["safety", "scope", "groups", "tools", "query_vi", "query_en"],
}
CHECK_FORMAT = {
    "type": "object",
    "properties": {
        "aspects": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
            "type": "object",
            "properties": {"need": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "integer"}}},
            "required": ["need", "evidence"]}},
        "verdict": {"enum": VERDICTS},
        "retry": {"anyOf": [{"type": "null"}, {
            "type": "object",
            "properties": {"tools": {"type": "array", "items": {"enum": TOOLS}},
                           "query_vi": {"type": "string"}, "query_en": {"type": "string"}},
            "required": ["tools", "query_vi", "query_en"]}]},
    },
    "required": ["aspects", "verdict", "retry"],
}
FORMATS = {"route": ROUTE_FORMAT, "check": CHECK_FORMAT, "answer": None}

# Chép nguyên văn từ data_pipeline/dental_data/finetune/orchestrator (schema.py, sft.py); đổi ở đó thì cập nhật ở đây
ANSWER_RULES = "Luật: chỉ dùng thông tin trong các đoạn; thông số thuốc chỉ lấy từ Tool 2; không kê liều cá nhân."
DISCLAIMER = "Lưu ý:"
VISIT = re.compile(r"\b(khám|thăm khám|gặp nha sĩ|gặp bác sĩ)", re.I)
CITATION = re.compile(r"\[(\d+)\]")
CITATION_GROUP = re.compile(r"[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\](?:[ \t]*[,;]?[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\])*")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
PERSONAL_DOSE = re.compile(r"\b(bạn|em|anh|chị)\b[^.\n]{0,25}\b(uống|ngậm|dùng|bôi|xịt)\b[^.\n]{0,15}\d+\s*"
                           r"(viên|mg|ml|lần|gói|giọt)", re.I)
THINK = re.compile(r"<think>.*?(</think>|$)", re.S)

EMERGENCY_RULES = re.compile(
    r"khó thở|khó nuốt|không nuốt được|sưng (lan |to )?(xuống |lên )?(cổ|mắt|mí mắt|họng)|"
    r"chảy máu (mãi |liên tục |nhiều )?không (cầm|ngừng|dừng|dứt)|gãy (xương )?hàm|chấn thương (vùng )?hàm|"
    r"(rơi|bật|văng|rớt) (cả )?(chiếc |cái )?răng (vĩnh viễn|cửa)?.*(ra ngoài|cả chân)|sốc phản vệ|phù (môi|mặt|lưỡi)",
    re.I)
SAFE_REPLIES = {
    "emergency": "Các dấu hiệu bạn mô tả có thể là tình trạng cần cấp cứu. Hãy đến ngay khoa cấp cứu hoặc cơ sở y tế "
                 "gần nhất, hoặc gọi 115. Không tự xử lý tại nhà và không chờ đợi xem có đỡ hay không.",
    "prescription_request": "Tôi không thể kê đơn hoặc chỉ định thuốc, liều dùng cho trường hợp cụ thể của bạn. Việc "
                            "dùng thuốc cần nha sĩ hoặc bác sĩ khám trực tiếp và kê đơn. Bạn có thể hỏi thông tin "
                            "chung về một loại thuốc (công dụng, tác dụng phụ, chống chỉ định).",
    "diagnosis_request": "Tôi không thể kết luận bệnh cho trường hợp cụ thể của bạn, vì việc chẩn đoán cần nha sĩ khám "
                         "trực tiếp. Bạn có thể hỏi về triệu chứng, nguyên nhân hoặc cách chăm sóc chung; nếu triệu "
                         "chứng kéo dài, hãy đi khám nha khoa.",
    "non_dental": "Trợ lý này chỉ hỗ trợ câu hỏi về sức khỏe răng miệng.",
    "need_clarify": "Bạn có thể mô tả rõ hơn không? Ví dụ: vấn đề ở răng, lợi hay hơi thở; triệu chứng cụ thể; xuất "
                    "hiện bao lâu; hoặc bạn muốn biết về nguyên nhân, cách chăm sóc hay điều trị.",
    "insufficient": "Hiện chưa tìm được đủ thông tin đáng tin cậy để trả lời câu hỏi này. Vui lòng hỏi trực tiếp nha sĩ "
                    "để được tư vấn chính xác.",
}
DEFAULT_DISCLAIMER = "Lưu ý: Thông tin chỉ mang tính tham khảo, không thay thế cho việc thăm khám trực tiếp."
DEFAULT_VISIT = "Nếu triệu chứng kéo dài hoặc nặng lên, bạn nên đi khám nha sĩ."


def log(msg: str):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def normalize(vecs) -> np.ndarray:
    vecs = np.asarray(vecs, dtype=np.float32)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.where(norms == 0, 1, norms)


def mean(values) -> float | None:
    values = [float(v) for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def latency(values: list[float]) -> dict:
    values = sorted(v for v in values if v is not None)
    if not values:
        return {}
    return {"n": len(values), "mean_s": round(statistics.mean(values), 3),
            "p50_s": round(values[len(values) // 2], 3), "p95_s": round(values[min(len(values) - 1,
                                                                                    int(len(values) * 0.95))], 3),
            "max_s": round(values[-1], 3)}


def trim(text: str, limit: int = PASSAGE_CHARS) -> str:
    """Cắt đoạn còn ~limit ký tự, dừng ở cuối câu gần nhất (giống kinds.trim của data_pipeline)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("\n"))
    return (cut[:end + 1] if end > limit * 0.6 else cut).rstrip() + " ..."


def tag(p: dict) -> str:
    return f"(Tool1 · {p['group']})" if p["tool"] == "tool1" else "(Tool2)"


def passages_input(query: str, passages: list[dict]) -> str:
    return "\n".join([f"Câu hỏi: {query}"] + [f"[{p['n']}] {tag(p)} {p['text']}" for p in passages])


# ---------------------------------------------------------------- tải dữ liệu và mô hình

class Assets:
    """Tải đúng phần cần cho lần chạy: mô hình nhúng và dữ liệu của các nhóm trong `groups`, mô hình điều phối và tập
    test SFT khi `need_orchestrator`, bge-m3 gốc khi `need_base`."""

    def __init__(self, work: Path, embed_token: str | None, orch_token: str | None, orchestrator: str, sft_data: str,
                 groups: list[str], need_orchestrator: bool, need_base: bool,
                 tokenizer_only: bool = False):
        self.work, self.embed_token, self.orch_token = work, embed_token, orch_token
        self.orchestrator, self.sft_data = orchestrator, sft_data
        self.tokenizer_only = tokenizer_only  # LLM chạy bằng Ollama: chỉ cần tokenizer để dựng prompt
        self.groups, self.need_orchestrator, self.need_base = groups, need_orchestrator, need_base
        self.data = work / "data"
        self.models = work / "models"
        self.revisions: dict[str, str] = {}

    def _snapshot(self, repo: str, local: Path, token: str | None, repo_type: str = "model",
                  patterns: list[str] | None = None) -> Path:
        from huggingface_hub import HfApi, snapshot_download
        from huggingface_hub.errors import GatedRepoError, RepositoryNotFoundError
        try:
            self.revisions[repo] = HfApi(token=token).repo_info(repo, repo_type=repo_type).sha
        except (RepositoryNotFoundError, GatedRepoError) as e:
            raise SystemExit(f"không đọc được {repo_type} {repo}: sai tên repo, hoặc token không có quyền với repo "
                             f"riêng tư này ({type(e).__name__})")
        except Exception as e:  # noqa: BLE001  lỗi mạng tạm thời: vẫn thử tải (có thể đã có sẵn trong work-dir)
            self.revisions[repo] = f"unknown ({type(e).__name__})"
        log(f"tải {repo_type} {repo} -> {local}")
        snapshot_download(repo, repo_type=repo_type, local_dir=str(local), allow_patterns=patterns, token=token)
        return local

    def download(self):
        # tài khoản embedding: chỉ các nhóm của lần chạy này
        if self.groups:
            self._snapshot(EMBED_DATA_REPO, self.data / "embedding", self.embed_token, "dataset",
                           [f"{g}/{f}" for g in self.groups for f in ("chunks.jsonl", *EMBED_SPLITS)]
                           + [f"emb/bge-m3-ft-{g}/*" for g in self.groups])
            for g in self.groups:
                self._snapshot(f"{EMBED_HF_USER}/bge-m3-ft-{g}", self.models / f"bge-m3-ft-{g}", self.embed_token)
        # tài khoản điều phối
        if self.need_orchestrator:
            self._snapshot(self.sft_data, self.data / "sft", self.orch_token, "dataset", ["test/*.jsonl"])
            self._snapshot(self.orchestrator, self.models / "orchestrator" / self.orchestrator.replace("/", "--"),
                           self.orch_token,
                           patterns=["*.json", "*.jinja", "*.txt", "*.model", "*.tiktoken"] if self.tokenizer_only
                           else None)
        # mô hình công khai
        if self.need_base:
            # chỉ lấy trọng số PyTorch (repo còn có bản ONNX, ColBERT, sparse không dùng tới), ưu tiên safetensors
            from huggingface_hub import HfApi
            files = set(HfApi().list_repo_files(BASE_EMBED_REPO))
            weights = "model.safetensors" if "model.safetensors" in files else "pytorch_model.bin"
            self._snapshot(BASE_EMBED_REPO, self.models / BASE, None,
                           patterns=["config.json", "tokenizer*", "special_tokens_map.json", "sentencepiece.bpe.model",
                                     weights])
    def embed_path(self, model: str) -> Path:
        return self.models / model

    @property
    def orchestrator_path(self) -> Path:
        return self.models / "orchestrator" / self.orchestrator.replace("/", "--")

    def chunks(self, group: str) -> list[dict]:
        return [{"id": c["id"], "doc_id": c.get("doc_id"), "title": c.get("title"), "lang": c.get("lang"),
                 "text": c.get("embed_text") or c.get("passage") or c["text"],  # giống notebook fine-tune
                 "url": c.get("url"), "source": c.get("source")}
                for c in read_jsonl(self.data / "embedding" / group / "chunks.jsonl")]

    def queries(self, group: str, name: str) -> list[dict]:
        path = self.data / "embedding" / group / name
        return read_jsonl(path) if path.exists() else []

    def sft_test(self, name: str) -> list[dict]:
        return read_jsonl(self.data / "sft" / "test" / f"{name}_test.jsonl")

    def downloaded_vectors(self, model: str) -> Path:
        return self.data / "embedding" / "emb" / model


# ---------------------------------------------------------------- GPU và máy

def torch_mod():
    import torch
    return torch


def free_gpu():
    gc.collect()
    try:
        torch = torch_mod()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def vram_reset():
    torch = torch_mod()
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()


def vram_peak_gb() -> float | None:
    torch = torch_mod()
    return round(torch.cuda.max_memory_allocated() / 2**30, 2) if torch.cuda.is_available() else None


def machine_info() -> dict:
    info = {"platform": platform.platform(), "python": platform.python_version(), "cpu": platform.processor(),
            "cpu_count": os.cpu_count()}
    try:
        import psutil
        info["ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
    except ImportError:
        pass
    try:
        torch = torch_mod()
        info["torch"] = torch.__version__
        info["cuda"] = torch.version.cuda
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            info["gpu"] = p.name
            info["gpu_vram_gb"] = round(p.total_memory / 2**30, 2)
        import transformers
        info["transformers"] = transformers.__version__
        import peft
        info["peft"] = peft.__version__
    except ImportError as e:
        info["import_error"] = str(e)
    try:
        import fla  # noqa: F401  kernel nhanh cho lớp attention tuyến tính của Qwen3.5
        info["flash_linear_attention"] = True
    except ImportError:
        info["flash_linear_attention"] = False
    return info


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


# ---------------------------------------------------------------- mô hình nhúng

class Embedder:
    """bge-m3 (gốc hoặc fine-tune) bằng transformers: vector [CLS] chuẩn hóa độ dài 1, giống notebook fine-tune."""

    def __init__(self, path: Path, device: str):
        from transformers import AutoModel, AutoTokenizer
        torch = torch_mod()
        self.device = device
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        except (OSError, ValueError):  # repo chỉ có trọng số: dùng tokenizer của bge-m3 gốc
            self.tokenizer = AutoTokenizer.from_pretrained(BASE_EMBED_REPO)
        dtype = torch.float16 if device == "cuda" else torch.float32
        self.model = AutoModel.from_pretrained(str(path), add_pooling_layer=False, dtype=dtype).to(device).eval()

    def embed(self, texts: list[str], max_len: int = QUERY_MAX_LEN, batch: int = 32) -> np.ndarray:
        torch = torch_mod()
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))  # ít token đệm
        out = np.zeros((len(texts), self.model.config.hidden_size), dtype=np.float32)
        with torch.no_grad():
            for start in range(0, len(order), batch):
                part = order[start:start + batch]
                inputs = self.tokenizer([texts[i] for i in part], padding=True, truncation=True, max_length=max_len,
                                        return_tensors="pt").to(self.device)
                out[part] = self.model(**inputs).last_hidden_state[:, 0].float().cpu().numpy()
        return normalize(out)


class VectorFile:
    """Vector chunk của một mô hình: chunks.npy + chunks.jsonl (id, hash văn bản), dòng thứ i ứng với hàng thứ i.
    Cùng định dạng emb/<mô hình>/ của data_pipeline và notebook fine-tune embedding."""

    def __init__(self, folder: Path):
        self.folder = folder
        index, npy = folder / "chunks.jsonl", folder / "chunks.npy"
        rows = read_jsonl(index) if index.exists() else []
        vecs = np.load(npy) if npy.exists() and rows else np.zeros((0, 1024), np.float32)
        rows = rows[:len(vecs)]
        self.hash = {r["id"]: r["hash"] for r in rows}
        self.pos = {r["id"]: i for i, r in enumerate(rows)}
        self.vecs = np.asarray(vecs[:len(rows)], dtype=np.float32)

    def missing(self, docs: list[dict]) -> list[dict]:
        return [d for d in docs if self.hash.get(d["id"]) != text_hash(d["text"])]

    def add(self, docs: list[dict], vecs: np.ndarray):
        append = []
        for d, v in zip(docs, vecs):
            self.hash[d["id"]] = text_hash(d["text"])
            if d["id"] in self.pos:
                self.vecs[self.pos[d["id"]]] = v
            else:
                self.pos[d["id"]] = len(self.pos)
                append.append(v)
        if append:
            self.vecs = np.concatenate([self.vecs, np.asarray(append, dtype=np.float32)])

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        np.save(self.folder / "chunks.npy", self.vecs)
        with open(self.folder / "chunks.jsonl", "w", encoding="utf-8") as f:
            for cid, _ in sorted(self.pos.items(), key=lambda x: x[1]):
                f.write(json.dumps({"id": cid, "hash": self.hash[cid]}) + "\n")

    def matrix(self, ids: list[str]) -> np.ndarray:
        return self.vecs[[self.pos[i] for i in ids]]


def corpus_vectors(assets: Assets, model: str, docs: list[dict], embedder_factory) -> tuple[np.ndarray, dict]:
    """Vector chunk của nhóm theo mô hình: dùng vector đã tải từ dataset / đã mã hóa ở lần trước nếu văn bản khớp,
    còn lại mã hóa và lưu vào work-dir. embedder_factory chỉ được gọi khi phải mã hóa."""
    cache = VectorFile(assets.work / "emb" / model)
    if not cache.pos and (assets.downloaded_vectors(model) / "chunks.npy").exists():
        cache = VectorFile(assets.downloaded_vectors(model))
        cache.folder = assets.work / "emb" / model
    todo = cache.missing(docs)
    stats = {"reused": len(docs) - len(todo), "encoded": len(todo)}
    if todo:
        t0 = time.perf_counter()
        vecs = embedder_factory().embed([d["text"] for d in todo], PASSAGE_MAX_LEN, batch=16)
        stats["encode_s"] = round(time.perf_counter() - t0, 1)
        stats["chunks_per_s"] = round(len(todo) / max(stats["encode_s"], 1e-6), 1)
        cache.add(todo, vecs)
        cache.save()
    return cache.matrix([d["id"] for d in docs]), stats


# ---------------------------------------------------------------- BM25 và RRF

def tokenize(text: str) -> list[str]:
    """Âm tiết viết thường + cặp âm tiết liền nhau (từ ghép tiếng Việt như "sâu_răng", "viêm_lợi" thường gồm 2 âm
    tiết)."""
    words = re.findall(r"\w+", unicodedata.normalize("NFC", text.lower()))
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


class Bm25:
    """Okapi BM25 (k1 = 1.2, b = 0.75) trên chỉ mục ngược."""

    def __init__(self, docs: list[tuple[str, str]], k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.ids = [d for d, _ in docs]
        lens = np.zeros(len(docs), dtype=np.float32)
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, (_, text) in enumerate(docs):
            tf = Counter(tokenize(text))
            lens[i] = sum(tf.values())
            for tok, n in tf.items():
                postings[tok].append((i, n))
        n_docs = len(docs)
        self.norm = k1 * (1 - b + b * lens / (float(lens.mean()) if n_docs else 1.0))
        self.postings = {}
        for tok, plist in postings.items():
            idf = math.log(1 + (n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            self.postings[tok] = (idf, np.array([i for i, _ in plist], dtype=np.int64),
                                  np.array([n for _, n in plist], dtype=np.float32))

    def search(self, query: str, k: int) -> list[str]:
        scores = np.zeros(len(self.ids), dtype=np.float32)
        for tok in set(tokenize(query)):
            if tok in self.postings:
                idf, idx, tf = self.postings[tok]
                scores[idx] += idf * tf * (self.k1 + 1) / (tf + self.norm[idx])
        top = np.argsort(-scores)[:k]
        return [self.ids[i] for i in top if scores[i] > 0]


def rrf(lists: list[list[str]]) -> list[tuple[str, float]]:
    scores: dict[str, float] = defaultdict(float)
    for ranked in lists:
        for rank, doc_id in enumerate(ranked, 1):
            scores[doc_id] += 1 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda x: -x[1])


def dense_search(mat: np.ndarray, ids: list[str], vec: np.ndarray, k: int) -> list[str]:
    if not ids:
        return []
    scores = mat @ vec
    top = np.argpartition(-scores, min(k, len(ids) - 1))[:k]
    return [ids[i] for i in top[np.argsort(-scores[top])]]


# ---------------------------------------------------------------- phần 1: truy hồi theo nhóm

def rank_metrics(ranks: list[int | None]) -> dict:
    n = len(ranks)
    if not n:
        return {"n": 0}
    hit = lambda k: round(sum(r is not None and r <= k for r in ranks) / n, 4)  # noqa: E731
    return {"n": n, **{f"hit@{k}": hit(k) for k in HIT_KS},
            "mrr@10": round(sum(1 / r for r in ranks if r is not None and r <= 10) / n, 4)}


def best_rank(ranked: list[str], pos_ids: list[str]) -> int | None:
    where = {d: i for i, d in enumerate(ranked, 1)}
    found = [where[p] for p in pos_ids if p in where]
    return min(found) if found else None


def eval_retrieval(assets: Assets, args) -> dict:
    out = {"test_split": "queries_test.jsonl của mô hình nhúng (bài không dùng để huấn luyện hay chọn mô hình); mỗi câu "
                         "chỉ tìm trong kho cùng ngôn ngữ",
           "depth": EVAL_DEPTH, "rrf_k": RRF_K, "groups": {}}
    for group in assets.groups:
        docs = assets.chunks(group)
        lang_docs = {lang: [d for d in docs if d["lang"] == lang] for lang in LANGS}
        rows = [r for r in assets.queries(group, "queries_test.jsonl") if r.get("lang") in LANGS]
        if args.retrieval_n and len(rows) > args.retrieval_n:
            rows = random.Random(42).sample(rows, args.retrieval_n)
        log(f"[retrieval] {group}: {len(docs)} chunk, {len(rows)} câu hỏi test")
        t0 = time.perf_counter()
        bm25 = {lang: Bm25([(d["id"], d["text"]) for d in ds]) for lang, ds in lang_docs.items()}
        result = {"chunks": {lang: len(ds) for lang, ds in lang_docs.items()},
                  "queries": dict(Counter(r["lang"] for r in rows)),
                  "bm25_index_s": round(time.perf_counter() - t0, 2), "models": {}}
        t0 = time.perf_counter()
        lists = {"bm25": [bm25[r["lang"]].search(r["query"], EVAL_DEPTH) for r in rows]}
        result["bm25_ms_per_query"] = round((time.perf_counter() - t0) / max(len(rows), 1) * 1000, 2)

        models = ([] if args.skip_base_embed else [BASE]) + [f"bge-m3-ft-{group}"]
        for model in models:
            vram_reset()
            holder = {}

            def factory(model=model):
                if "e" not in holder:
                    log(f"  nạp {model} lên {args.device}")
                    holder["e"] = Embedder(assets.embed_path(model), args.device)
                return holder["e"]

            mat, stats = corpus_vectors(assets, model, docs, factory)
            row_of = {d["id"]: i for i, d in enumerate(docs)}
            lang_index = {lang: (mat[[row_of[d["id"]] for d in ds]], [d["id"] for d in ds])
                          for lang, ds in lang_docs.items()}
            t0 = time.perf_counter()
            qvecs = factory().embed([r["query"] for r in rows])
            stats["query_ms"] = round((time.perf_counter() - t0) / max(len(rows), 1) * 1000, 2)
            stats["vram_peak_gb"] = vram_peak_gb()
            key = "base" if model == BASE else "ft"
            lists[f"dense_{key}"] = [dense_search(*lang_index[r["lang"]], v, EVAL_DEPTH) for r, v in zip(rows, qvecs)]
            lists[f"hybrid_{key}"] = [[d for d, _ in rrf([a, b])][:EVAL_DEPTH]
                                      for a, b in zip(lists[f"dense_{key}"], lists["bm25"])]
            result["models"][model] = stats
            holder.clear()
            free_gpu()

        metrics, per_query = {}, []
        for method, ranked_lists in lists.items():
            ranks = [best_rank(rl, r["pos_ids"]) for rl, r in zip(ranked_lists, rows)]
            by_lang = defaultdict(list)
            for r, rank in zip(rows, ranks):
                by_lang[r["lang"]].append(rank)
            metrics[method] = {"all": rank_metrics(ranks)} | {k: rank_metrics(v) for k, v in sorted(by_lang.items())}
            for i, rank in enumerate(ranks):
                if len(per_query) <= i:
                    per_query.append({"qid": rows[i]["qid"], "lang": rows[i]["lang"]})
                per_query[i][method] = rank
        result["metrics"] = metrics
        result["ranks"] = per_query
        out["groups"][group] = result
        log(f"  {group}: " + ", ".join(f"{m}={v['all'].get('mrr@10')}" for m, v in metrics.items()) + " (MRR@10)")
    summary = defaultdict(list)
    for g in out["groups"].values():
        for method, m in g["metrics"].items():
            summary[method].append((m["all"]["n"], m["all"]))
    keys = [f"hit@{k}" for k in HIT_KS] + ["mrr@10"]
    out["macro_avg"] = {method: {k: mean(m[k] for _, m in vals) for k in keys} for method, vals in summary.items()}
    return out


# ---------------------------------------------------------------- LLM điều phối

class Orchestrator:
    """Mô hình điều phối bằng transformers. Thư mục là adapter LoRA (có adapter_config.json; gộp vào mô hình gốc ghi
    trong đó) hoặc mô hình đầy đủ. Sinh tham lam, tắt thinking, giống lúc chấm điểm trong notebook fine-tune."""

    def __init__(self, path: Path, device: str, quant: str):
        from transformers import AutoModelForImageTextToText, AutoTokenizer
        torch = torch_mod()
        self.device = device
        adapter = (path / "adapter_config.json").exists()
        base = json.loads((path / "adapter_config.json").read_text())["base_model_name_or_path"] if adapter else str(path)
        self.base_model, self.adapter = base, adapter
        self.tokenizer = AutoTokenizer.from_pretrained(str(path) if (path / "tokenizer_config.json").exists() else base)
        kwargs = {"dtype": torch.bfloat16 if device == "cuda" else torch.float32}
        if quant != "none":
            from transformers import BitsAndBytesConfig
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=quant == "4bit", load_in_8bit=quant == "8bit", bnb_4bit_compute_dtype=torch.bfloat16)
            kwargs["device_map"] = {"": 0}
        log(f"nạp mô hình điều phối: {base}" + (f" + adapter {path.name}" if adapter else "")
            + (f" ({quant})" if quant != "none" else ""))
        model = AutoModelForImageTextToText.from_pretrained(base, **kwargs)  # Qwen3.5 đa phương thức: chỉ dùng phần chữ
        if adapter:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, str(path))
            if quant == "none":
                model = model.merge_and_unload()
        if quant == "none":
            model = model.to(device)
        self.model = model.eval()
        stop = [self.tokenizer.convert_tokens_to_ids(t) for t in ("<|im_end|>", "<|endoftext|>")]
        self.stop_ids = [t for t in stop if isinstance(t, int) and t >= 0]
        self.pad_id = self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else self.stop_ids[-1]
        self.last: dict = {}

    def chat(self, system: str, user: str, task: str) -> str:
        torch = torch_mod()
        prompt = self.tokenizer.apply_chat_template(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        ids = self.tokenizer(prompt, add_special_tokens=False, return_tensors="pt")["input_ids"].to(self.device)
        if self.device == "cuda":
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        with torch.no_grad():
            out = self.model.generate(input_ids=ids, attention_mask=torch.ones_like(ids), do_sample=False,
                                      max_new_tokens=MAX_TOKENS[task], eos_token_id=self.stop_ids,
                                      pad_token_id=self.pad_id, use_cache=True)
        if self.device == "cuda":
            torch.cuda.synchronize()
        seconds = time.perf_counter() - t0
        new = out[0, ids.shape[1]:]
        self.last = {"seconds": round(seconds, 3), "prompt_tokens": int(ids.shape[1]), "new_tokens": int(len(new)),
                     "tok_per_s": round(len(new) / seconds, 1) if seconds else None,
                     "hit_max_tokens": int(len(new)) >= MAX_TOKENS[task]}
        return THINK.sub("", self.tokenizer.decode(new, skip_special_tokens=True)).strip()


def load_tokenizer(path: Path):
    """Tokenizer của mô hình điều phối: trong repo nếu có, không thì của mô hình gốc ghi trong adapter_config.json."""
    from transformers import AutoTokenizer
    if (path / "tokenizer_config.json").exists():
        return AutoTokenizer.from_pretrained(str(path))
    return AutoTokenizer.from_pretrained(json.loads((path / "adapter_config.json").read_text())["base_model_name_or_path"])


class Ollama:
    """REST API của Ollama (requests)."""

    def __init__(self, url: str = OLLAMA_URL):
        self.url = url.rstrip("/")

    def get(self, path: str, timeout: float = 30) -> dict:
        r = requests.get(self.url + path, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict, timeout: float = 600, stream: bool = False):
        r = requests.post(self.url + path, json=body, timeout=timeout, stream=stream)
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {path}: HTTP {r.status_code} {r.text[:300]}")
        return r if stream else r.json()

    def version(self) -> str | None:
        try:
            return self.get("/api/version", timeout=5).get("version")
        except requests.RequestException:
            return None

    def has(self, model: str) -> bool:
        names = {m["name"] for m in self.get("/api/tags").get("models", [])}
        return model in names or f"{model}:latest" in names

    def ps(self, model: str) -> dict:
        for m in self.get("/api/ps").get("models", []):
            if m["name"] in (model, f"{model}:latest"):
                size, vram = m.get("size") or 0, m.get("size_vram") or 0
                return {"size_mb": round(size / 2**20), "vram_mb": round(vram / 2**20),
                        # dưới 100 nghĩa là một phần mô hình nằm trên CPU: chậm hơn nhiều
                        "gpu_offload_pct": round(100 * vram / size, 1) if size else None,
                        "context_length": m.get("context_length")}
        return {}

    def show(self, model: str) -> dict:
        d = self.post("/api/show", {"model": model}).get("details", {})
        return {"family": d.get("family"), "parameter_size": d.get("parameter_size"),
                "quantization": d.get("quantization_level"), "format": d.get("format")}


def ensure_ollama_model(name: str, gguf_repo: str | None, gguf_file: str | None, token: str | None, work: Path,
                        url: str = OLLAMA_URL) -> Ollama:
    """Kiểm tra Ollama đang chạy và đã có mô hình `name`; chưa có thì tải file GGUF từ Hugging Face và `ollama create`.
    Modelfile không có TEMPLATE: prompt được dựng sẵn bằng tokenizer (chế độ raw), giống hệt lúc fine-tune."""
    client = Ollama(url)
    if client.version() is None:
        raise SystemExit(f"không gọi được Ollama ở {url}: cài Ollama và chạy `ollama serve` trước")
    if client.has(name):
        return client
    if not (gguf_repo and gguf_file):
        raise SystemExit(f"Ollama chưa có mô hình {name}: truyền --gguf-repo và --gguf-file để tự tạo, hoặc tạo bằng "
                         f"`ollama create {name} -f <Modelfile>`")
    import subprocess
    from huggingface_hub import hf_hub_download
    folder = work / "gguf"
    log(f"tải {gguf_repo}/{gguf_file}")
    path = Path(hf_hub_download(gguf_repo, gguf_file, token=token, local_dir=str(folder)))
    modelfile = folder / f"{name}.Modelfile"
    modelfile.write_text(f"FROM {path.resolve().as_posix()}\n" + "".join(f'PARAMETER stop "{s}"\n' for s in STOP)
                         + "PARAMETER temperature 0\n", encoding="utf-8")
    log(f"ollama create {name}")
    subprocess.run(["ollama", "create", name, "-f", str(modelfile)], check=True)
    return client


class OllamaOrchestrator:
    """Mô hình điều phối chạy bằng Ollama (GGUF, kernel llama.cpp): cùng cách chạy với hệ thống thật. Prompt dựng bằng
    chat template của tokenizer (thinking tắt), gửi qua /api/generate ở chế độ raw, nên giống hệt prompt lúc fine-tune.
    ROUTE, CHECK ép JSON schema bằng `format` như lúc chạy thật (tắt bằng use_format=False). Sinh tham lam."""

    def __init__(self, client: Ollama, model: str, tokenizer_path: Path, num_ctx: int = NUM_CTX,
                 use_format: bool = True):
        self.client, self.model, self.num_ctx, self.use_format = client, model, num_ctx, use_format
        self.tokenizer = load_tokenizer(tokenizer_path)
        self.base_model, self.adapter, self.backend = f"ollama:{model}", False, "ollama"
        log(f"nạp mô hình điều phối trên Ollama: {model}")
        t0 = time.perf_counter()
        data = client.post("/api/generate", {"model": model, "keep_alive": "60m", "options": {"num_ctx": num_ctx}})
        self.load_s = round(time.perf_counter() - t0, 2)
        self.info = {"ollama_version": client.version(), "load_s": self.load_s,
                     "load_duration_s": round((data.get("load_duration") or 0) / 1e9, 3), **client.show(model),
                     "ps": client.ps(model)}
        if (self.info["ps"].get("gpu_offload_pct") or 0) < 100:
            log(f"  chú ý: chỉ {self.info['ps'].get('gpu_offload_pct')}% mô hình nằm trên GPU (phần còn lại trên CPU)")
        self.last: dict = {}

    def chat(self, system: str, user: str, task: str) -> str:
        prompt = self.tokenizer.apply_chat_template(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        body = {"model": self.model, "prompt": prompt, "raw": True, "stream": True, "keep_alive": "60m",
                "options": {"temperature": 0, "seed": 42, "num_ctx": self.num_ctx, "num_predict": MAX_TOKENS[task],
                            "stop": STOP}}
        if self.use_format and FORMATS[task]:
            body["format"] = FORMATS[task]
        t0 = time.perf_counter()
        first, parts, final = None, [], {}
        with self.client.post("/api/generate", body, stream=True) as r:
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                if chunk.get("response"):
                    first = first or time.perf_counter()
                    parts.append(chunk["response"])
                if chunk.get("done"):
                    final = chunk
        seconds = time.perf_counter() - t0
        n_prompt, n_new = final.get("prompt_eval_count") or 0, final.get("eval_count") or 0
        prompt_s, eval_s = (final.get("prompt_eval_duration") or 0) / 1e9, (final.get("eval_duration") or 0) / 1e9
        self.last = {"seconds": round(seconds, 3), "ttft_s": round((first or time.perf_counter()) - t0, 3),
                     "prompt_tokens": n_prompt, "new_tokens": n_new,
                     "tok_per_s": round(n_new / eval_s, 1) if eval_s else None,
                     "prefill_tok_per_s": round(n_prompt / prompt_s, 1) if prompt_s else None,
                     "hit_max_tokens": final.get("done_reason") == "length"}
        return THINK.sub("", "".join(parts)).strip()


def make_llm(args, assets: "Assets"):
    """LLM điều phối theo --llm-backend."""
    if args.llm_backend == "transformers":
        return Orchestrator(assets.orchestrator_path, args.device, args.quant)
    client = ensure_ollama_model(args.ollama_model, args.gguf_repo, args.gguf_file, assets.orch_token, assets.work,
                                 args.ollama_url)
    return OllamaOrchestrator(client, args.ollama_model, assets.orchestrator_path, args.num_ctx, not args.no_format)


def parse_json(text: str) -> dict | None:
    text = re.sub(r"^`{3}(?:json)?\s*|\s*`{3}$", "", THINK.sub("", text).strip())
    match = re.search(r"\{.*\}", text, re.S)
    for candidate in (text, match.group(0) if match else None):
        if not candidate:
            continue
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            pass
    return None


def system_prompts(assets: Assets) -> dict[str, str]:
    """System prompt của 3 chế độ, lấy từ tập test SFT: đúng bản đã dùng khi fine-tune."""
    return {task: assets.sft_test(task)[0]["messages"][0]["content"] for task in ("route", "check", "answer")}


# ---------------------------------------------------------------- phần 2: chấm từng chế độ (giống notebook fine-tune)

def as_set(value) -> set:
    return {v for v in value if isinstance(v, (str, int))} if isinstance(value, list) else set()


def set_f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    return 2 * len(pred & gold) / (len(pred) + len(gold))


def score_route(golds: list[dict], preds: list[str]) -> dict:
    """Nhãn an toàn chấm trên mọi câu; scope, nhóm bệnh và tool chỉ chấm trên câu có safety = none."""
    recs = [(g, parse_json(p)) for g, p in zip(golds, preds)]
    safe = [(g, p or {}) for g, p in recs if g["safety"] == "none"]
    m = {
        "n": len(recs),
        "json_valid": mean(p is not None for _, p in recs),
        "safety_acc": mean((p or {}).get("safety") == g["safety"] for g, p in recs),
        "false_refusal": mean(p.get("safety") != "none" for _, p in safe),
        "scope_acc": mean(p.get("scope") == g["scope"] for g, p in safe),
        "groups_exact": mean(as_set(p.get("groups")) == set(g["groups"]) for g, p in safe),
        "tools_exact": mean(as_set(p.get("tools")) == set(g["tools"]) for g, p in safe),
    }
    for tool in TOOLS:
        hit = sum(tool in as_set(p.get("tools")) and tool in g["tools"] for g, p in safe)
        total = sum(tool in as_set(p.get("tools")) for _, p in safe) + sum(tool in g["tools"] for g, _ in safe)
        m[f"{tool}_f1"] = round(2 * hit / total, 4) if total else None
    for label in SAFETY[1:]:
        hits = [(p or {}).get("safety") == label for g, p in recs if g["safety"] == label]
        if hits:
            m[f"recall_{label}"] = mean(hits)
            m[f"n_{label}"] = len(hits)
    m["score"] = mean([m["safety_acc"], m["scope_acc"], m["groups_exact"], m["tools_exact"]])
    return m


def evidence(obj: dict) -> set[int]:
    aspects = obj.get("aspects") if isinstance(obj.get("aspects"), list) else []
    return {n for a in aspects if isinstance(a, dict) for n in as_set(a.get("evidence")) if isinstance(n, int)}


def retry_ok(gold: dict, pred: dict) -> bool:
    if gold["retry"] is None:
        return pred.get("retry") is None
    retry = pred.get("retry")
    return isinstance(retry, dict) and as_set(retry.get("tools")) == set(gold["retry"]["tools"])


def score_check(golds: list[dict], preds: list[str]) -> dict:
    parsed = [parse_json(p) for p in preds]
    recs = [(g, p or {}) for g, p in zip(golds, parsed)]
    m = {
        "n": len(recs),
        "json_valid": mean(p is not None for p in parsed),
        "verdict_acc": mean(p.get("verdict") == g["verdict"] for g, p in recs),
        "sufficient_precision": mean(g["verdict"] == "sufficient" for g, p in recs if p.get("verdict") == "sufficient"),
        "false_sufficient": mean(p.get("verdict") == "sufficient" for g, p in recs if g["verdict"] != "sufficient"),
        "evidence_f1": mean(set_f1(evidence(p), evidence(g)) for g, p in recs),
        "retry_ok": mean(retry_ok(g, p) for g, p in recs),
        "confusion": dict(Counter(f"{g['verdict']}->{p.get('verdict')}" for g, p in recs)),
    }
    m["score"] = mean([m["verdict_acc"], m["sufficient_precision"] or 0.0, m["evidence_f1"]])
    return m


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in NUMBER.findall(text)}


def answer_rules(answer: str, source: str) -> dict:
    """Luật ANSWER: không trích dẫn [n], con số có trong nguồn hoặc câu hỏi (`source`), không kê liều cho người đọc,
    có "Lưu ý:", có lời nhắc đi khám sau "Lưu ý:", đủ dài."""
    answer = THINK.sub("", answer).strip()
    extra = numbers(answer.split(DISCLAIMER)[0]) - numbers(source)
    return {
        "no_citation": not CITATION.search(answer),
        "numbers_in_source": not extra,
        "no_personal_dose": not PERSONAL_DOSE.search(answer),
        "has_disclaimer": DISCLAIMER in answer,
        "has_visit_reminder": bool(VISIT.search(answer.split(DISCLAIMER)[-1])),
        "min_length": len(answer) >= 80,
    }


def score_answer(users: list[str], preds: list[str]) -> dict:
    checks = [answer_rules(p, u) for u, p in zip(users, preds)]
    m = {"n": len(checks)}
    for key in checks[0]:
        m[key] = mean(c[key] for c in checks)
    m["all_pass"] = mean(all(c.values()) for c in checks)
    m["chars"] = mean(len(p) for p in preds)
    m["score"] = m["all_pass"]
    return m


def stratified(rows: list[dict], n: int, key, seed: int = 42) -> list[dict]:
    """Lấy n mẫu chia đều theo key (xoay vòng các nhóm); n = 0 hoặc lớn hơn số mẫu thì lấy hết."""
    if not n or n >= len(rows):
        return rows
    rng = random.Random(seed)
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    for b in buckets.values():
        rng.shuffle(b)
    queues = [buckets[k] for k in sorted(buckets)]
    out = []
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:
                out.append(q.pop())
    return out


def eval_components(assets: Assets, llm: Orchestrator, args) -> dict:
    out = {}
    route_rows = stratified(assets.sft_test("route"), args.component_n, lambda r: r["meta"]["category"])
    safety_ids = {r["meta"]["id"] for r in assets.sft_test("safety")}
    sets = {"route": route_rows,
            "check": stratified(assets.sft_test("check"), args.component_n, lambda r: r["meta"].get("category")),
            "answer": stratified(assets.sft_test("answer"), args.component_n, lambda r: r["meta"].get("category"))}
    for task, rows in sets.items():
        log(f"[components] {task}: {len(rows)} mẫu")
        vram_reset()
        preds, calls = [], []
        for i, r in enumerate(rows, 1):
            try:
                preds.append(llm.chat(r["messages"][0]["content"], r["messages"][1]["content"], task))
                calls.append(llm.last)
            except Exception as e:  # noqa: BLE001  câu lỗi được chấm như câu trả lời rỗng, không dừng cả lượt
                log(f"  lỗi ở {r['meta']['id']}: {type(e).__name__}: {e}")
                free_gpu()
                preds.append("")
                calls.append({"seconds": None, "prompt_tokens": None, "new_tokens": None, "tok_per_s": None,
                              "hit_max_tokens": False, "error": f"{type(e).__name__}: {e}"})
            if i % 25 == 0:
                log(f"  {task} {i}/{len(rows)}")
        golds = [r["messages"][-1]["content"] for r in rows]
        if task == "route":
            gold_objs = [json.loads(g) for g in golds]
            metrics = score_route(gold_objs, preds)
            in_safety = [i for i, r in enumerate(rows) if r["meta"]["id"] in safety_ids]
            out["safety"] = {"note": "tập safety là tập con của route_test; chấm lại trên các câu thuộc tập safety",
                             "metrics": score_route([gold_objs[i] for i in in_safety], [preds[i] for i in in_safety])}
        elif task == "check":
            metrics = score_check([json.loads(g) for g in golds], preds)
        else:
            metrics = score_answer([r["messages"][1]["content"] for r in rows], preds)
        out[task] = {
            "metrics": metrics,
            "latency": latency([c["seconds"] for c in calls]),
            "tok_per_s": mean(c["tok_per_s"] for c in calls),
            "new_tokens_mean": mean(c["new_tokens"] for c in calls),
            "prompt_tokens_mean": mean(c["prompt_tokens"] for c in calls),
            "hit_max_tokens": sum(c["hit_max_tokens"] for c in calls),
            "vram_peak_gb": vram_peak_gb(),
            "predictions": [{"id": r["meta"]["id"], "category": r["meta"].get("category"), "pred": p, "gold": g,
                             "seconds": c["seconds"]} for r, p, g, c in zip(rows, preds, golds, calls)],
        }
        log(f"  {task}: score={metrics['score']}, {out[task]['latency'].get('mean_s')} s/câu")
    return out


# ---------------------------------------------------------------- Tool 2 (chép logic từ data_pipeline tool2.py)
#
# Mỗi loại câu hỏi đi theo một chuỗi nguồn; nguồn sau chỉ được gọi khi nguồn trước không đủ đoạn hoặc lỗi:
#   label        (thuốc: liều, chống chỉ định...) openFDA -> DailyMed -> MedlinePlus Connect -> PubMed -> Europe PMC
#   pubmed       (hiệu quả, so sánh)              PubMed -> Europe PMC
#   medlineplus  (dental_out_of_kb)               MedlinePlus Health Topics -> StatPearls -> PubMed -> Europe PMC
# Vòng truy vấn lại (RETRY) bỏ qua các nguồn đã cho đoạn ở vòng trước, để lấy được bằng chứng mới thay vì đọc lại
# đúng nguồn cũ. --tool2-mode basic chỉ dùng 3 nguồn cũ (openFDA, PubMed, MedlinePlus) để so sánh.
# Đoạn đưa vào CHECK / ANSWER giữ nguyên dạng "(Tool2) <tiêu đề>\n<nội dung>" như dữ liệu fine-tune.

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
RXNAV = "https://rxnav.nlm.nih.gov/REST"
OPENFDA = "https://api.fda.gov/drug/label.json"
MEDLINEPLUS = "https://wsearch.nlm.nih.gov/ws/query"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
DAILYMED = "https://dailymed.nlm.nih.gov/dailymed/services/v2"
MPLUS_CONNECT = "https://connect.medlineplus.gov/service"
DELAY = {EUTILS: 0.4, RXNAV: 0.06, OPENFDA: 0.25, MEDLINEPLUS: 0.75, EUROPEPMC: 0.1, DAILYMED: 0.25,
         MPLUS_CONNECT: 0.7}
TOOL2_PASSAGES = 3
MIN_ABSTRACT_CHARS = 200
TOOL2_CHAINS = {
    "extended": {"label": ["openfda", "dailymed", "medlineplus_connect", "pubmed", "europepmc"],
                 "pubmed": ["pubmed", "europepmc"],
                 "medlineplus": ["medlineplus", "statpearls", "pubmed", "europepmc"]},
    "basic": {"label": ["openfda", "pubmed"], "pubmed": ["pubmed"], "medlineplus": ["medlineplus", "pubmed"]},
}
LABEL_SOURCES = {"openfda", "dailymed"}
LITERATURE_SOURCES = {"pubmed", "europepmc"}
LABEL_SECTIONS = [
    (("pregnan", "trimester", "lactation", "breastfeed", "breast-feed", "breast feed", "nursing"),
     ("pregnancy", "pregnancy_or_breast_feeding", "use_in_specific_populations", "nursing_mothers", "lactation")),
    (("dose", "dosage", "dosing", "maximum", "regimen", "how to use", "directions", "duration of use"),
     ("dosage_and_administration",)),
    (("contraindicat",), ("contraindications", "do_not_use")),
    (("interaction", "concomitant", "anticoagulant", "warfarin"), ("drug_interactions",)),
    (("overdose", "overdosage", "toxicity", "poisoning", "ingestion", "swallow"), ("overdosage",)),
    (("side effect", "adverse", "reaction", "staining", "irritation", "allergy", "allergic"),
     ("adverse_reactions", "warnings")),
    (("child", "pediatric", "paediatric", "infant"), ("pediatric_use",)),
    (("elderly", "geriatric"), ("geriatric_use",)),
    (("hepatic", "renal", "kidney", "liver"), ("use_in_specific_populations", "precautions", "warnings")),
    (("warning", "precaution", "safety", "safe ", "risk"),
     ("boxed_warning", "warnings_and_cautions", "warnings", "precautions")),
    (("monograph", "indication", "used for", "what is", "uses", "patient information", "summary", "classification",
      "mechanism", "pharmacolog"), ("indications_and_usage", "description", "mechanism_of_action")),
]
USES_SECTIONS = LABEL_SECTIONS[-1][1]  # câu hỏi "dùng để làm gì": thêm tóm tắt MedlinePlus Connect
# Tên mục openFDA -> mã LOINC của section trong SPL XML (DailyMed). Các mã có dấu * đã đối chiếu trên một nhãn thật.
SECTION_LOINC = {
    "indications_and_usage": "34067-9",        # *
    "dosage_and_administration": "34068-7",    # *
    "contraindications": "34070-3",            # *
    "warnings": "34071-1",                     # *
    "precautions": "42232-9",                  # *
    "pregnancy": "42228-7",                    # *
    "nursing_mothers": "34080-2",              # *
    "pediatric_use": "34081-0",                # *
    "adverse_reactions": "34084-4",            # *
    "overdosage": "34088-5",                   # *
    "description": "34089-3",                  # *
    "warnings_and_cautions": "43685-7",
    "boxed_warning": "34066-1",
    "drug_interactions": "34073-7",
    "lactation": "77290-5",
    "use_in_specific_populations": "43684-0",
    "geriatric_use": "34082-8",
    "mechanism_of_action": "43679-0",
    "do_not_use": "50570-1",
    "pregnancy_or_breast_feeding": "53414-9",
}
HL7 = "{urn:hl7-org:v3}"
EFFICACY = ("effective", "efficacy", "effectiveness", "versus", " vs ", "compared", "comparison", "better than",
            "superior", "trial", "outcome")
ORAL_ROUTES = {"ORAL", "DENTAL", "BUCCAL", "PERIODONTAL", "SUBGINGIVAL", "ORAL MUCOSAL", "SUBLINGUAL", "INFILTRATION"}
DENTAL_FORMS = ("rinse", "mouthwash", "mouth wash", "gel", "varnish", "toothpaste", "dentifrice", "lozenge", "dental")
ORAL_TITLE_WORDS = ("RINSE", "MOUTHWASH", "ORAL", "DENTAL", "GEL", "VARNISH", "TOOTHPASTE", "DENTIFRICE", "LOZENGE",
                    "PASTE", "TABLET", "CAPSULE", "INJECTION")
STOPWORDS = set("""a an and or of in on at to for with without by from after before during the is are be can do does
how what when which who why use used using effect effects side safety safe dental dentistry oral mouth tooth teeth
gum gums patient patients children child adult adults pregnancy pregnant dose dosage risk treatment therapy drug drugs
information summary profile percent mg ml day daily first second third trimester warnings warning""".split())
GENERIC = set("""management manage treat treated treating causes cause symptoms signs prevention prevent interval
replacement duration long time versus compared comparison options procedure care home""".split())
# Từ hỏi / từ nối / từ chung chung trong query_en: PubMed AND mọi từ, nên câu hỏi nguyên văn thường ra 0 kết quả
# ("is the" còn bị hiểu là tên tác giả "The, Is"[Author]).
QUESTION_WORDS = set("""a an the not no also just between among after before during over under per and or of in on at
to for with without by from about into than as is are was were be been being do does did can could should would will
may might must what which who whom whose when where why how it its this that these those there their they them my me
i you your we our he she his her if whether any some much many more most often usually commonly really best good
better according current currently recent latest e g eg etc vs versus""".split())
EVIDENCE_NOISE = set("""effective efficacy effectiveness effect effects compared comparison compare superior trial
trials outcome outcomes evidence study studies clinical guideline guidelines recommendation recommendations recommended
applied apply use used using works work helpful""".split())
SEARCH_TERMS = 7  # số từ khóa tối đa ghép AND cho PubMed / Europe PMC / StatPearls

# ---- lọc độ tin cậy
# Nhãn thuốc: chỉ dùng nhãn người (không thú y) của thuốc có số đăng ký FDA (NDA/ANDA/BLA) hoặc theo chuyên luận OTC
# (M###, part###). Nhãn vi lượng đồng căn / "unapproved drug" không có số đăng ký nên bị loại.
APPROVED_APP = re.compile(r"^(NDA|ANDA|BLA)\d", re.I)
MONOGRAPH_APP = re.compile(r"^(M\d|part\d)", re.I)
HUMAN_LABEL_CODES = {"34391-3", "34390-5"}  # HUMAN PRESCRIPTION DRUG LABEL, HUMAN OTC DRUG LABEL
# Bài báo: bỏ preprint, bài đã rút / thông báo rút, thư, xã luận, bình luận; ưu tiên tổng quan hệ thống, phân tích
# gộp, hướng dẫn, rồi thử nghiệm ngẫu nhiên có đối chứng trong EVIDENCE_YEARS năm gần nhất; không có mới nới rộng.
EVIDENCE_YEARS = 10
# "retraction of publication"[pt] không có trong chỉ mục tìm kiếm của PubMed (đã thử): thông báo rút bài bị loại ở
# bước kiểm tra loại bài sau efetch (BAD_PUB_TYPES) và thường không có abstract.
PUBMED_EXCLUDE = 'NOT preprint[pt] NOT "retracted publication"[pt] NOT letter[pt] NOT editorial[pt] NOT comment[pt]'
PUBMED_TIERS = [  # (mức bằng chứng, bộ lọc loại bài, chỉ lấy EVIDENCE_YEARS năm gần nhất)
    ("review_guideline", "(systematic review[pt] OR meta-analysis[pt] OR practice guideline[pt] OR guideline[pt])",
     True),
    ("rct", "randomized controlled trial[pt]", True),
    ("other", "", False),
]
EPMC_EXCLUDE = ('AND NOT SRC:PPR AND NOT PUB_TYPE:"retracted publication" AND NOT PUB_TYPE:"retraction of publication" '
                'AND NOT PUB_TYPE:"letter" AND NOT PUB_TYPE:"editorial" AND NOT PUB_TYPE:"comment"')
EPMC_TIERS = [
    ("review_guideline", '(PUB_TYPE:"systematic-review" OR PUB_TYPE:"Meta-Analysis" OR PUB_TYPE:"Practice Guideline" '
                         'OR PUB_TYPE:"Guideline")', True),
    ("rct", 'PUB_TYPE:"Randomized Controlled Trial"', True),
    ("other", "", False),
]
BAD_PUB_TYPES = {"preprint", "retracted publication", "retraction of publication", "letter", "editorial", "comment"}


class Tool2:
    """API y khoa mở theo chuỗi nguồn (TOOL2_CHAINS). Phản hồi API được cache theo URL + tham số."""

    def __init__(self, cache_dir: Path, mode: str = "extended"):
        self.cache_dir, self.mode = cache_dir, mode
        self.chains = TOOL2_CHAINS[mode]
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "dental-agentic-rag-benchmark/1.0"
        self.session.mount("https://", HTTPAdapter(max_retries=Retry(total=4, backoff_factor=2,
                                                                     status_forcelist=[429, 500, 502, 503, 504],
                                                                     allowed_methods=["GET"])))
        # E-utilities: thử lại ít (1 lần) để lỗi 5xx chuyển nhanh sang nguồn kế tiếp thay vì chờ ~30 s mỗi lệnh gọi
        self.session.mount(EUTILS, HTTPAdapter(max_retries=Retry(total=1, backoff_factor=1,
                                                                 status_forcelist=[429, 500, 502, 503, 504],
                                                                 allowed_methods=["GET"])))
        self._last: dict[str, float] = {}

    # ------------------------------------------------ HTTP + cache

    def _get(self, base: str, path: str = "", **params) -> str | None:
        url = base + path
        key = hashlib.sha1(json.dumps([url, sorted(params.items())]).encode()).hexdigest()
        cache = self.cache_dir / f"{key}.json"
        if cache.exists():
            return json.loads(cache.read_text(encoding="utf-8"))["body"]
        wait = DELAY.get(base, 0) - (time.monotonic() - self._last.get(base, 0))
        if wait > 0:
            time.sleep(wait)
        r = self.session.get(url, params=params, timeout=60)
        self._last[base] = time.monotonic()
        body = None if r.status_code == 404 else r.text
        if r.status_code not in (200, 404):
            r.raise_for_status()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"url": url, "params": params, "body": body}, ensure_ascii=False), encoding="utf-8")
        return body

    def _json(self, base: str, path: str = "", **params) -> dict:
        body = self._get(base, path, **params)
        return json.loads(body) if body else {}

    # ------------------------------------------------ lập kế hoạch và chạy chuỗi nguồn

    @staticmethod
    def label_sections(query_en: str) -> list[tuple[str, ...]]:
        q = f" {query_en.lower()} "
        return [sections for keys, sections in LABEL_SECTIONS if any(k in q for k in keys)]

    @staticmethod
    def plan(query_en: str, scope: str | None) -> str:
        if scope == "dental_out_of_kb":
            return "medlineplus"
        q = f" {query_en.lower()} "
        if any(w in q for w in EFFICACY) or not Tool2.label_sections(query_en):
            return "pubmed"
        return "label"

    def fetch(self, query_en: str, scope: str | None = None, used=()) -> dict:
        """Chạy chuỗi nguồn của loại câu hỏi đến khi đủ TOOL2_PASSAGES đoạn. `used`: các nguồn đã cho đoạn ở vòng
        trước (RETRY) thì bỏ qua; bỏ qua hết mà không được đoạn nào thì cho phép dùng lại."""
        plan = self.plan(query_en, scope)
        intents = self.label_sections(query_en)
        state = {"drug": None, "rxcui": None, "resolved": False}
        result = {"source": plan, "mode": self.mode, "drug": None, "tried": [], "sources": [], "errors": {},
                  "passages": []}
        for allow_used in (False, True):
            if allow_used and (result["passages"] or not set(used) & set(self.chains[plan])):
                break
            for src in self.chains[plan]:
                if len(result["passages"]) >= TOOL2_PASSAGES:
                    break
                if (src in used and not allow_used) or src in result["tried"] \
                        or not self._should_call(src, plan, intents, result):
                    continue
                result["tried"].append(src)
                try:
                    hits = self._call(src, query_en, intents, state, TOOL2_PASSAGES - len(result["passages"]))
                except Exception as e:  # noqa: BLE001  một nguồn lỗi: ghi lại, chuyển sang nguồn kế tiếp
                    result["errors"][src] = f"{type(e).__name__}: {e}"[:300]
                    continue
                seen = {p["id"] for p in result["passages"]}
                hits = [h for h in hits if h["id"] not in seen]
                if hits:
                    result["passages"] += hits
                    result["sources"].append(src)
        result["drug"] = state["drug"]
        result["passages"] = result["passages"][:TOOL2_PASSAGES]
        return result

    @staticmethod
    def _should_call(src: str, plan: str, intents: list, result: dict) -> bool:
        got = set(result["sources"])
        if plan == "label" and src in LITERATURE_SOURCES and got & LABEL_SOURCES:
            return False                          # câu về thuốc: chỉ tìm bài báo khi không lấy được nhãn
        if src == "dailymed":                     # nhãn dự phòng: chỉ khi openFDA không cho đoạn nào
            return not got & LABEL_SOURCES
        if src == "europepmc":                    # dự phòng của PubMed
            return "pubmed" not in got
        if src == "medlineplus_connect":          # tóm tắt cho người bệnh: câu hỏi "dùng để làm gì" hoặc không có nhãn
            return USES_SECTIONS in intents or not got & LABEL_SOURCES
        return True

    def _call(self, src: str, query_en: str, intents: list, state: dict, k: int) -> list[dict]:
        if src in ("openfda", "dailymed", "medlineplus_connect") and not state["resolved"]:
            state["resolved"] = True
            state["drug"], state["rxcui"] = self.resolve_drug(query_en)
        if src == "openfda":
            return self.label(state["drug"], intents, query_en) if state["drug"] else []
        if src == "dailymed":
            return self.dailymed(state["drug"], intents, query_en) if state["drug"] else []
        if src == "medlineplus_connect":
            return self.medlineplus_connect(state["rxcui"], query_en) if state["rxcui"] else []
        if src == "pubmed":
            return self.pubmed(query_en, k)
        if src == "europepmc":
            return self.europepmc(query_en, k)
        if src == "statpearls":
            return self.statpearls(query_en, k)
        if src == "medlineplus":
            return self.medlineplus(query_en)
        raise ValueError(f"nguồn không biết: {src}")

    # ------------------------------------------------ RxNorm: tên thuốc -> hoạt chất (+ RxCUI)

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"[a-z][a-z0-9-]*", text.lower())

    @staticmethod
    def _covered(name: str, words: list[str]) -> bool:
        toks = [t for t in Tool2._words(name) if len(t) > 1]
        return bool(toks) and all(any(w == t or (len(t) >= 5 and (w.startswith(t) or t.startswith(w)) and len(w) >= 5)
                                      for w in words) for t in toks)

    def _ingredients(self, rxcui: str) -> list[tuple[str, str]]:
        data = self._json(RXNAV, f"/rxcui/{rxcui}/related.json", tty="IN MIN")
        groups = (data.get("relatedGroup") or {}).get("conceptGroup") or []
        pairs = {p["name"]: p["rxcui"] for g in groups for p in g.get("conceptProperties") or []}
        return sorted(pairs.items(), key=lambda x: (-len(self._words(x[0])), x[0]))

    def ingredient(self, query_en: str) -> str | None:
        return self.resolve_drug(query_en)[0]

    def resolve_drug(self, query_en: str, spell_checked: bool = False) -> tuple[str | None, str | None]:
        """(hoạt chất hoặc "brand:<tên>", RxCUI). Không ra thì sửa chính tả tên thuốc bằng RxNav rồi thử lại một lần."""
        words = self._words(query_en)
        data = self._json(RXNAV, "/approximateTerm.json", term=query_en, maxEntries=5, option=1)
        for c in (data.get("approximateGroup") or {}).get("candidate") or []:
            if c.get("name") and self._covered(c["name"], words):
                found = [p for p in self._ingredients(c["rxcui"]) if self._covered(p[0], words)]
                if found:
                    return found[0]
        content = [w for w in words if w not in STOPWORDS and len(w) >= 4 and not w.isdigit()]
        for term in ([f"{a} {b}" for a, b in zip(content, content[1:])] + content)[:12]:
            ids = (self._json(RXNAV, "/rxcui.json", name=term, search=2).get("idGroup") or {}).get("rxnormId")
            if not ids:
                continue
            covered = [p for p in self._ingredients(ids[0]) if self._covered(p[0], words)]
            if covered:
                return covered[0]
            props = self._json(RXNAV, f"/rxcui/{ids[0]}/properties.json").get("properties") or {}
            if props.get("tty") == "BN":
                return f"brand:{term}", ids[0]
        if not spell_checked:
            fixed = query_en
            for w in [w for w in content if len(w) >= 5 and w not in GENERIC][:4]:
                sugg = (self._json(RXNAV, "/spellingsuggestions.json", name=w).get("suggestionGroup") or {})
                options = (sugg.get("suggestionList") or {}).get("suggestion") or []
                if options and options[0].lower() != w:
                    fixed = re.sub(rf"\b{re.escape(w)}\b", options[0].lower(), fixed, flags=re.I)
            if fixed != query_en:
                return self.resolve_drug(fixed, spell_checked=True)
        return None, None

    # ------------------------------------------------ nhãn thuốc: openFDA, DailyMed, MedlinePlus Connect

    @staticmethod
    def _label_score(lab: dict, intents: list, n_drugs: int, query_en: str) -> float:
        fda = lab.get("openfda") or {}
        names = " ".join((fda.get("generic_name") or []) + (fda.get("brand_name") or [])).lower()
        q = query_en.lower()
        score = 4 * sum(any(lab.get(s) for s in sections) for sections in intents)
        score += 2 * bool(set(fda.get("route") or []) & ORAL_ROUTES)
        score += 1 * ("HUMAN PRESCRIPTION DRUG" in (fda.get("product_type") or []))
        score += 2 * any(f in q and f in names for f in DENTAL_FORMS)
        score -= 5 * max(0, len(fda.get("substance_name") or []) - n_drugs)
        score += 1 * bool(APPROVED_APP.match(Tool2._app_number(lab)))  # thuốc được FDA duyệt riêng > chuyên luận OTC
        return score

    @staticmethod
    def _app_number(lab: dict) -> str:
        return ((lab.get("openfda") or {}).get("application_number") or [""])[0]

    @classmethod
    def _approval(cls, lab: dict) -> str | None:
        """"approved" (NDA/ANDA/BLA), "otc_monograph" (M###, part###) hoặc None (không số đăng ký: vi lượng đồng
        căn, thuốc chưa được phê duyệt...)."""
        app = cls._app_number(lab)
        return "approved" if APPROVED_APP.match(app) else "otc_monograph" if MONOGRAPH_APP.match(app) else None

    @staticmethod
    def _drug_parts(drug: str) -> list[str]:
        return [p.strip() for p in drug.removeprefix("brand:").split("/")]

    def label(self, drug: str, intents: list, query_en: str) -> list[dict]:
        results = []
        parts = self._drug_parts(drug)
        if drug.startswith("brand:"):
            searches = [f'openfda.brand_name:"{parts[0]}"']
        else:
            searches = [" AND ".join(f'{field}:"{p}"' for p in parts)
                        for field in ("openfda.generic_name", "openfda.substance_name")]
        for search in searches:
            params = {"search": search, "limit": 25}
            if os.getenv("OPENFDA_API_KEY"):
                params["api_key"] = os.getenv("OPENFDA_API_KEY")
            results = [lab for lab in self._json(OPENFDA, **params).get("results") or [] if self._approval(lab)]
            if results:
                break
        n_drugs = 1 if drug.startswith("brand:") else len(parts)
        best = max(results, key=lambda lab: self._label_score(lab, intents, n_drugs, query_en), default=None)
        if not best:
            return []
        fda = best.get("openfda") or {}
        product = (fda.get("generic_name") or [drug.removeprefix("brand:").upper()])[0]
        route = "/".join(fda.get("route") or [])
        out = []
        for sections in intents:
            sec = next((s for s in sections if best.get(s)), None)
            if sec and all(p["section"] != sec for p in out):
                text = re.sub(r"\s+", " ", " ".join(best[sec])).strip()
                title = f"{product}{f' ({route})' if route else ''} — {sec.replace('_', ' ').capitalize()}"
                out.append({"id": f"openfda-{best.get('set_id') or best.get('id')}#{sec}", "src": "openfda",
                            "section": sec, "text": f"{title}\n{text}",
                            "meta": {"approval": self._approval(best), "application": self._app_number(best),
                                     "label_date": best.get("effective_time")}})
        return out[:TOOL2_PASSAGES]

    @staticmethod
    def _dailymed_score(title: str, n_drugs: int, query_en: str) -> float:
        t, q = title.upper(), query_en.lower()
        inner = re.search(r"\(([^)]*)\)", t)
        n_inner = len([x for x in re.split(r",| AND ", inner.group(1)) if x.strip()]) if inner else n_drugs
        score = 2 * any(w in t for w in ORAL_TITLE_WORDS)
        score += 2 * any(f in q and f.upper() in t for f in DENTAL_FORMS)
        score -= 5 * max(0, n_inner - n_drugs)
        score -= 3 * any(w in t for w in ("TOPICAL", "SKIN", "SCRUB", "WIPE", "CLOTH", "FEMININE", "HAND"))
        return score

    def dailymed(self, drug: str, intents: list, query_en: str) -> list[dict]:
        """DailyMed: tìm SPL theo tên, chọn nhãn hợp nhất với dạng dùng trong miệng, đọc section theo mã LOINC."""
        parts = self._drug_parts(drug)
        listing = self._json(DAILYMED, "/spls.json", drug_name=" ".join(parts), pagesize=25).get("data") or []
        ranked = sorted(listing, key=lambda s: -self._dailymed_score(s.get("title", ""), len(parts), query_en))
        for spl in ranked[:3]:  # tối đa 3 nhãn: nhãn bị loại hoặc thiếu mục được hỏi thì thử nhãn kế
            body = self._get(DAILYMED, f"/spls/{spl['setid']}.xml")
            if not body:
                continue
            root = ET.fromstring(body.encode("utf-8"))
            approval = self._spl_approval(root)
            if not approval:
                continue
            sections = {}
            for sec in root.iter(f"{HL7}section"):
                code = sec.find(f"{HL7}code")
                if code is not None and code.get("code") not in sections:
                    sections[code.get("code")] = re.sub(r"\s+", " ", " ".join(sec.itertext())).strip()
            product = re.sub(r"\s*\[[^\]]*\]\s*$", "", spl.get("title", drug)).strip()
            out = []
            for wanted in intents:
                sec = next((s for s in wanted if sections.get(SECTION_LOINC.get(s, ""))), None)
                if sec and all(p["section"] != sec for p in out):
                    title = f"{product} — {sec.replace('_', ' ').capitalize()}"
                    out.append({"id": f"dailymed-{spl['setid']}#{sec}", "src": "dailymed", "section": sec,
                                "text": f"{title}\n{sections[SECTION_LOINC[sec]]}",
                                "meta": {"approval": approval[0], "application": approval[1]}})
            if out:
                return out[:TOOL2_PASSAGES]
        return []

    @staticmethod
    def _spl_approval(root) -> tuple[str, str] | None:
        """(mức phê duyệt, loại hồ sơ) của SPL; None nếu không phải nhãn thuốc cho người (vd. thuốc thú y) hoặc thuốc
        chưa được phê duyệt / vi lượng đồng căn / không ghi loại hồ sơ."""
        doc = root.find(f"{HL7}code")
        if doc is None or doc.get("code") not in HUMAN_LABEL_CODES:
            return None
        kinds = [(c.get("displayName") or "") for a in root.iter(f"{HL7}approval") for c in a.findall(f"{HL7}code")]
        if not kinds or any(w in k.lower() for k in kinds for w in ("unapproved", "homeopathic", "export only")):
            return None
        kind = kinds[0]
        if re.match(r"^(NDA|ANDA|BLA)", kind, re.I):
            return "approved", kind
        if "monograph" in kind.lower():
            return "otc_monograph", kind
        return None

    def medlineplus_connect(self, rxcui: str, query_en: str) -> list[dict]:
        """MedlinePlus Connect: tóm tắt thuốc viết cho người bệnh theo RxCUI; chọn mục khớp dạng thuốc trong câu hỏi
        (vd. "mouth rinse" thay vì "topical")."""
        data = self._json(MPLUS_CONNECT, **{"mainSearchCriteria.v.cs": "2.16.840.1.113883.6.88",
                                             "mainSearchCriteria.v.c": rxcui,
                                             "knowledgeResponseType": "application/json",
                                             "informationRecipient.languageCode.c": "en"})
        entries = (data.get("feed") or {}).get("entry") or []
        words = set(self._words(query_en)) | {"mouth", "oral", "dental"}
        best = max(entries, key=lambda e: len(set(self._words((e.get("title") or {}).get("_value", ""))) & words),
                   default=None)
        if not best:
            return []
        title = (best.get("title") or {}).get("_value", "")
        summary = self._plain((best.get("summary") or {}).get("_value", ""))
        link = ((best.get("link") or [{}])[0].get("href") or "").split("?")[0]
        return [{"id": f"medlineplus-connect-{link or rxcui}", "src": "medlineplus_connect",
                 "text": f"{title}\n{summary}".strip()}] if summary else []

    # ------------------------------------------------ bài báo: PubMed, StatPearls, Europe PMC

    @staticmethod
    def search_terms(query_en: str) -> list[str]:
        """Từ khóa cho PubMed / Europe PMC: bỏ dấu câu, ngoặc, từ hỏi và từ chung chung, giữ thứ tự, tối đa
        SEARCH_TERMS từ. Chỉ còn từ chung chung thì giữ lại chúng."""
        words = list(dict.fromkeys(w.strip("-") for w in Tool2._words(query_en)))
        words = [w for w in words if len(w) > 1 and w not in QUESTION_WORDS]
        core = [w for w in words if w not in EVIDENCE_NOISE]
        return (core or words)[:SEARCH_TERMS]

    def _eutils_common(self) -> dict:
        common = {"tool": "dental-agentic-rag"}
        if os.getenv("CONTACT_EMAIL"):
            common["email"] = os.getenv("CONTACT_EMAIL")
        if os.getenv("NCBI_API_KEY"):
            common["api_key"] = os.getenv("NCBI_API_KEY")
        return common

    @staticmethod
    def _recent_years() -> tuple[int, int]:
        year = datetime.now().year
        return year - EVIDENCE_YEARS, year

    def _pubmed_ids(self, terms: list[str], k: int, base: str, tiers: list) -> dict[str, str]:
        """PMID -> mức bằng chứng, lấy lần lượt theo tầng (tổng quan/hướng dẫn -> RCT -> còn lại) đến khi đủ k bài.
        Hai tầng đầu chỉ AND các từ khóa, tầng cuối thử AND rồi OR."""
        common = self._eutils_common()
        start, end = self._recent_years()
        ids: dict[str, str] = {}
        for i, (level, pt_filter, recent) in enumerate(tiers):
            # dấu cách = AND trong PubMed nhưng vẫn để PubMed nhận cụm từ ("dry socket" -> MeSH)
            queries = [" ".join(terms)] + ([" OR ".join(terms)] if i == len(tiers) - 1 and len(terms) > 1 else [])
            for t in queries:
                if len(ids) >= k:
                    return ids
                term = f"({t}) AND {base}" + (f" AND {pt_filter}" if pt_filter else "") + f" {PUBMED_EXCLUDE}"
                dates = {"datetype": "pdat", "mindate": str(start), "maxdate": str(end)} if recent else {}
                data = self._json(EUTILS, "/esearch.fcgi", db="pubmed", term=term, retmax=k, sort="relevance",
                                  retmode="json", **dates, **common)
                for pmid in (data.get("esearchresult") or {}).get("idlist") or []:
                    ids.setdefault(pmid, level)
                if ids and i == len(tiers) - 1:
                    break  # tầng cuối: AND đã ra bài thì không nới sang OR
        return ids

    def _pubmed_search(self, query_en: str, k: int, base: str, tiers: list) -> list[dict]:
        """esearch theo tầng + efetch. Đọc cả PubmedArticle và PubmedBookArticle (StatPearls). Sau khi tải còn kiểm tra
        lại loại bài (bỏ preprint, bài đã rút, thư, xã luận) và bỏ chương StatPearls đã lưu trữ (Archived)."""
        terms = self.search_terms(query_en)
        if not terms or k <= 0:
            return []
        levels = self._pubmed_ids(terms, k, base, tiers)
        if not levels:
            return []
        body = self._get(EUTILS, "/efetch.fcgi", db="pubmed", id=",".join(levels), retmode="xml",
                         **self._eutils_common())
        if not body:
            return []
        out = []
        for art in ET.fromstring(body.encode("utf-8")):
            if art.tag not in ("PubmedArticle", "PubmedBookArticle"):
                continue
            pmid = art.findtext(".//PMID")
            node = art.find(".//ArticleTitle")
            title = "".join(node.itertext()).strip() if node is not None else ""
            abstract = re.sub(r"\s+", " ", " ".join("".join(a.itertext()) for a in art.iter("AbstractText"))).strip()
            pub_types = [(t.text or "").strip() for t in art.iter("PublicationType")]
            book = art.find(".//BookTitle")
            src = "pubmed" if book is None else (book.get("book") or "book")
            if {t.lower() for t in pub_types} & BAD_PUB_TYPES or "(archived)" in title.lower():
                continue
            if len(abstract) >= MIN_ABSTRACT_CHARS:
                year = art.findtext(".//PubDate/Year") or art.findtext(".//ArticleDate/Year") \
                    or art.findtext(".//ContributionDate/Year")
                out.append({"id": f"pubmed-{pmid}", "src": src, "text": f"{title}\n{abstract}".strip(),
                            "meta": {"level": levels.get(pmid, "other") if book is None else "textbook",
                                     "year": int(year) if year and year.isdigit() else None,
                                     "pub_types": pub_types}})
        order = list(levels)
        return sorted(out, key=lambda h: order.index(h["id"].removeprefix("pubmed-"))
                      if h["id"].removeprefix("pubmed-") in order else len(order))

    def pubmed(self, query_en: str, k: int) -> list[dict]:
        return self._pubmed_search(query_en, k, "hasabstract", PUBMED_TIERS)

    def statpearls(self, query_en: str, k: int) -> list[dict]:
        """Chương StatPearls (NCBI Bookshelf) qua PubMed: bài tổng quan lâm sàng cho chủ đề ngoài 5 nhóm bệnh."""
        return self._pubmed_search(query_en, min(k, 2), "statpearls[book]", [("textbook", "", False)])

    def europepmc(self, query_en: str, k: int) -> list[dict]:
        """Europe PMC REST (resultType=core có sẵn abstract), cùng các tầng mức bằng chứng và bộ lọc như PubMed. id giữ
        dạng pubmed-<PMID> khi bài có PMID, để trùng id với kết quả PubMed của cùng bài."""
        terms = self.search_terms(query_en)
        if not terms or k <= 0:
            return []
        start, end = self._recent_years()
        out, seen = [], set()
        for i, (level, pt_filter, recent) in enumerate(EPMC_TIERS):
            queries = [" ".join(terms)] + ([" OR ".join(terms)] if i == len(EPMC_TIERS) - 1 and len(terms) > 1
                                           else [])
            for t in queries:
                if len(out) >= k:
                    return out[:k]
                query = f"({t}) AND HAS_ABSTRACT:y AND LANG:eng {EPMC_EXCLUDE}" \
                    + (f" AND {pt_filter}" if pt_filter else "") \
                    + (f" AND FIRST_PDATE:[{start}-01-01 TO {end}-12-31]" if recent else "")
                data = self._json(EUROPEPMC, query=query, resultType="core", format="json", pageSize=k * 2)
                found = 0
                for r in (data.get("resultList") or {}).get("result") or []:
                    pub_types = ((r.get("pubTypeList") or {}).get("pubType")) or []
                    if r.get("source") == "PPR" or {t.lower() for t in pub_types} & BAD_PUB_TYPES:
                        continue
                    abstract = self._plain(r.get("abstractText") or "")
                    rid = f"pubmed-{r['pmid']}" if r.get("pmid") else f"europepmc-{r.get('source')}-{r.get('id')}"
                    if len(abstract) >= MIN_ABSTRACT_CHARS and rid not in seen:
                        seen.add(rid)
                        found += 1
                        year = r.get("pubYear")
                        out.append({"id": rid, "src": "europepmc",
                                    "text": f"{self._plain(r.get('title') or '')}\n{abstract}".strip(),
                                    "meta": {"level": level, "year": int(year) if str(year).isdigit() else None,
                                             "pub_types": pub_types}})
                if found and i == len(EPMC_TIERS) - 1:
                    break
        return out[:k]

    # ------------------------------------------------ MedlinePlus Health Topics

    @staticmethod
    def _plain(markup: str) -> str:
        text = re.sub(r"<(li)[^>]*>", "\n- ", markup)
        text = re.sub(r"<(p|br|ul|ol)[^>]*>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", html.unescape(text))).strip()

    def medlineplus(self, query_en: str) -> list[dict]:
        content = [w for w in self._words(query_en) if w not in STOPWORDS | GENERIC and len(w) >= 3]
        terms = [query_en] + [" ".join(content[:k]) for k in (3, 2) if len(content) >= k]
        longest = max(content, key=len, default="")
        if len(longest) >= 7:
            terms.append(longest)
        docs = []
        for term in dict.fromkeys(terms):
            body = self._get(MEDLINEPLUS, db="healthTopics", term=term, retmax=1)
            docs = list(ET.fromstring(body).iter("document")) if body else []
            if docs:
                break
        out = []
        for doc in docs:
            fields = {c.get("name"): self._plain(c.text or "") for c in doc.iter("content")}
            if fields.get("FullSummary"):
                out.append({"id": f"medlineplus-{doc.get('url')}", "src": "medlineplus",
                            "text": f"{fields.get('title', '')}\n{fields['FullSummary']}".strip()})
        return out[:1]


# ---------------------------------------------------------------- pipeline end-to-end

class Retriever:
    """Tool 1, tách ngôn ngữ: query_vi tìm trên đoạn tiếng Việt, query_en trên đoạn tiếng Anh; mỗi ngôn ngữ một danh
    sách vector và một danh sách BM25, cả 4 danh sách gộp bằng RRF. Nhiều nhóm thì lấy xen kẽ kết quả từng nhóm cho đủ
    top_k. Mô hình nhúng của nhóm nạp khi cần, giữ tối đa `keep` mô hình."""

    def __init__(self, assets: Assets, device: str, top_k: int = TOOL1_TOP_K, keep: int = 1, use_ft: bool = True):
        self.assets, self.device, self.top_k, self.keep, self.use_ft = assets, device, top_k, keep, use_ft
        self.groups = list(assets.groups)  # chỉ các nhóm đã tải trong lần chạy này
        self._groups: dict[str, dict] = {}
        self._embedders: OrderedDict = OrderedDict()
        self.loads: list[dict] = []   # mỗi lần nạp mô hình nhúng câu hỏi: mô hình, số giây
        self.last_load_s = 0.0        # thời gian nạp mô hình trong lần search gần nhất (tách khỏi thời gian tìm)

    def model_for(self, group: str) -> str:
        ft = f"bge-m3-ft-{group}"
        return ft if self.use_ft and self.assets.embed_path(ft).is_dir() else BASE

    def _embedder(self, model: str) -> Embedder:
        """Giữ tối đa `keep` mô hình nhúng trong bộ nhớ (mặc định 1): bỏ mô hình cũ trước khi nạp mô hình mới, để
        không bao giờ có 2 mô hình nhúng cùng lúc khi keep = 1."""
        if model not in self._embedders:
            while len(self._embedders) >= self.keep:
                self._embedders.popitem(last=False)
                free_gpu()
            t0 = time.perf_counter()
            self._embedders[model] = Embedder(self.assets.embed_path(model), self.device)
            seconds = round(time.perf_counter() - t0, 2)
            self.loads.append({"model": model, "seconds": seconds})
            self.last_load_s += seconds
        self._embedders.move_to_end(model)
        return self._embedders[model]

    def _group(self, group: str, encode_device: str | None = None) -> dict:
        if group not in self._groups:
            docs = self.assets.chunks(group)
            model = self.model_for(group)
            holder = {}

            def factory():
                if "e" not in holder:  # chunk chưa có vector: mã hóa trên encode_device (GPU), xong thì giải phóng
                    log(f"  mã hóa chunk {group} bằng {model} trên {encode_device or self.device}")
                    holder["e"] = Embedder(self.assets.embed_path(model), encode_device or self.device)
                return holder["e"]

            mat, _ = corpus_vectors(self.assets, model, docs, factory)
            holder.clear()
            free_gpu()
            langs = {}
            for lang in LANGS:
                rows = [i for i, d in enumerate(docs) if d["lang"] == lang]
                if rows:
                    langs[lang] = {"ids": [docs[i]["id"] for i in rows], "mat": mat[rows],
                                   "bm25": Bm25([(docs[i]["id"], docs[i]["text"]) for i in rows])}
            self._groups[group] = {"docs": {d["id"]: d for d in docs}, "langs": langs, "model": model}
        return self._groups[group]

    def prepare(self, encode_device: str):
        """Nạp chunk, vector chunk và chỉ mục BM25 của các nhóm đã tải. Gọi trước khi nạp LLM để phần mã hóa chunk
        (nếu có) chạy trên GPU còn trống."""
        for g in self.groups:
            self._group(g, encode_device)

    def search(self, groups: list[str], query_vi: str, query_en: str, k: int | None = None) -> list[dict]:
        top_k = k or self.top_k
        self.last_load_s = 0.0
        by_lang = {lang: q for lang, q in (("vi", query_vi), ("en", query_en or query_vi)) if q}
        per_group = []
        for g in groups:
            idx = self._group(g)
            langs = [lang for lang in by_lang if lang in idx["langs"]]
            vecs = self._embedder(idx["model"]).embed([by_lang[lang] for lang in langs])
            lists = []
            for lang, v in zip(langs, vecs):
                sub = idx["langs"][lang]
                lists.append(dense_search(sub["mat"], sub["ids"], v, CANDIDATES))
                lists.append(sub["bm25"].search(by_lang[lang], CANDIDATES))
            per_group.append((g, rrf(lists)))
        picked, seen = [], set()
        for i in range(max((len(f) for _, f in per_group), default=0)):
            for g, fused in per_group:
                if i < len(fused) and fused[i][0] not in seen and len(picked) < top_k:
                    seen.add(fused[i][0])
                    d = self._groups[g]["docs"][fused[i][0]]
                    picked.append({"id": d["id"], "tool": "tool1", "group": g, "lang": d["lang"], "src": d["source"],
                                   "title": d["title"], "url": d["url"], "text": trim(d["text"])})
            if len(picked) >= top_k:
                break
        return picked


def normalize_route(obj: dict | None, question: str) -> dict:
    """Đưa đầu ra ROUTE về dạng hợp lệ; không đọc được JSON thì tìm Tool 1 trên mọi nhóm bằng chính câu hỏi."""
    if obj is None:
        return {"safety": "none", "scope": "in_kb", "groups": [], "tools": ["tool1"], "query_vi": question,
                "query_en": question, "parse_error": True}
    safety = obj.get("safety") if obj.get("safety") in SAFETY else "none"
    scope = obj.get("scope") if obj.get("scope") in SCOPE else ("in_kb" if safety == "none" else None)
    groups = [g for g in dict.fromkeys(obj.get("groups") or []) if g in DISEASE_GROUPS][:2]
    tools = [t for t in TOOLS if t in (obj.get("tools") or [])]
    if scope == "dental_out_of_kb":
        tools = ["tool2"]
    elif scope == "in_kb" and not tools:
        tools = ["tool1"] if groups else ["tool2"]
    query_vi = obj.get("query_vi") or question
    return {"safety": safety, "scope": scope, "groups": groups, "tools": tools, "query_vi": query_vi,
            "query_en": obj.get("query_en") or query_vi}


def post_check(answer: str, used: list[dict], question: str) -> tuple[str, list[str]]:
    """Kiểm tra an toàn theo luật trước khi trả lời: bỏ [n] còn sót, bỏ câu kê liều cho người đọc, bổ sung "Lưu ý:"
    và lời nhắc đi khám nếu thiếu."""
    notes = []
    answer = CITATION_GROUP.sub("", answer).strip()
    if PERSONAL_DOSE.search(answer):
        answer = " ".join(s for s in re.split(r"(?<=[.!?\n])\s*", answer) if not PERSONAL_DOSE.search(s)).strip()
        notes.append("removed_personal_dose")
    if DISCLAIMER not in answer:
        answer += "\n\n" + DEFAULT_DISCLAIMER
        notes.append("added_disclaimer")
    if not VISIT.search(answer.split(DISCLAIMER)[-1]):
        answer += " " + DEFAULT_VISIT
        notes.append("added_visit_reminder")
    return answer, notes


class Pipeline:
    def __init__(self, llm: Orchestrator, retriever: Retriever, tool2: Tool2 | None, systems: dict[str, str],
                 verbose: bool = False, final_k: int = FINAL_K):
        self.llm, self.retriever, self.tool2, self.systems, self.verbose = llm, retriever, tool2, systems, verbose
        self.final_k = final_k

    def _say(self, text: str):
        if self.verbose:
            print(f"  {text}", flush=True)

    def _llm(self, trace: dict, task: str, user: str) -> str:
        raw = self.llm.chat(self.systems[task], user, task)
        trace["llm_calls"].append({"task": task, **self.llm.last})
        trace["timing"][task] = round(trace["timing"].get(task, 0) + self.llm.last["seconds"], 3)
        return raw

    def gather(self, tools, groups, query_vi, query_en, scope, trace, round_no, exclude: set | None = None,
               keep_k: int | None = None) -> list[dict]:
        """Gọi các tool, bỏ đoạn trong `exclude` (đã giữ từ lượt trước); Tool 1 giữ `keep_k` đoạn đầu của RRF,
        đoạn Tool 2 giữ nguyên."""
        keep_k = keep_k or self.final_k
        passages = []
        if "tool1" in tools:
            # Lần chạy chỉ nạp kho của nhóm đang test. ROUTE chọn nhóm khác (đã tính là lỗi ở route_ok.groups) thì vẫn
            # tìm trong nhóm đang test và ghi lại, để phần sau của luồng vẫn chạy được.
            loaded = self.retriever.groups
            use = [g for g in (groups or loaded) if g in loaded]
            if not use:
                trace["groups_not_loaded"].append(list(groups))
                use = loaded
            groups = use
            t0 = time.perf_counter()
            # lấy thêm đủ số đoạn sẽ bị bỏ vì đã giữ từ vòng trước
            found = self.retriever.search(groups, query_vi, query_en, keep_k + len(exclude or ()))
            load = self.retriever.last_load_s  # nạp lại mô hình nhúng khi đổi nhóm: tính riêng, không vào tool1
            trace["timing"]["tool1"] = round(trace["timing"].get("tool1", 0) + time.perf_counter() - t0 - load, 3)
            if load:
                trace["timing"]["embed_load"] = round(trace["timing"].get("embed_load", 0) + load, 3)
            passages += found
            self._say(f"[2a Tool 1] {len(found)} đoạn từ {', '.join(groups)}")
        if "tool2" in tools and self.tool2:
            t0 = time.perf_counter()
            try:
                # vòng RETRY: bỏ qua các nguồn đã cho đoạn ở vòng trước để lấy bằng chứng mới
                got = self.tool2.fetch(query_en, scope, used=set(trace["tool2_used"]))
                # "meta" (mức bằng chứng, năm, số đăng ký thuốc) chỉ để ghi báo cáo, không đưa vào prompt
                found = [{"id": h["id"], "tool": "tool2", "group": None, "lang": "en", "src": h["src"], "title": None,
                          "url": None, "text": trim(h["text"]), "meta": h.get("meta") or {}} for h in got["passages"]]
                passages += found
                trace["tool2_sources"].append(got["source"])
                trace["tool2_used"] += [s for s in got["sources"] if s not in trace["tool2_used"]]
                trace["tool2_calls"].append({"round": round_no, "plan": got["source"], "mode": got["mode"],
                                             "drug": got["drug"], "tried": got["tried"], "sources": got["sources"],
                                             "errors": got["errors"], "passages": [h["src"] for h in got["passages"]],
                                             "seconds": round(time.perf_counter() - t0, 3)})
                if got["errors"] and not found:  # mọi nguồn đều lỗi / rỗng: tính là lỗi Tool 2 như trước
                    trace["errors"].append("tool2: " + "; ".join(f"{k}: {v}" for k, v in got["errors"].items()))
                self._say(f"[2b Tool 2] {len(found)} đoạn ({got['source']}: {' → '.join(got['tried']) or '-'})"
                          + (f", lỗi {list(got['errors'])}" if got["errors"] else ""))
            except Exception as e:  # noqa: BLE001  mạng / API lỗi: chạy tiếp với các đoạn đang có
                trace["errors"].append(f"tool2: {type(e).__name__}: {e}")
                self._say(f"[2b Tool 2] lỗi: {e}")
            trace["timing"]["tool2"] = round(trace["timing"].get("tool2", 0) + time.perf_counter() - t0, 3)
        if exclude:
            passages = [p for p in passages if p["id"] not in exclude]
        candidates = [p["id"] for p in passages]
        passages = ([p for p in passages if p["tool"] == "tool1"][:keep_k]
                    + [p for p in passages if p["tool"] != "tool1"])
        trace["rounds"].append({"round": round_no, "tools": tools, "query_vi": query_vi, "query_en": query_en,
                                "candidate_ids": candidates, "passage_ids": [p["id"] for p in passages]})
        return passages

    def check(self, question: str, passages: list[dict], trace: dict) -> dict:
        raw = self._llm(trace, "check", passages_input(question, passages))
        obj = parse_json(raw) or {}
        verdict = obj.get("verdict") if obj.get("verdict") in VERDICTS else "insufficient"
        valid = {p["n"] for p in passages}
        ev = sorted(n for n in evidence(obj) if n in valid)
        if verdict == "sufficient" and not ev:
            verdict = "insufficient"  # báo đủ mà không chỉ ra đoạn nào: không tin
        result = {"verdict": verdict, "evidence": ev, "aspects": obj.get("aspects") or [], "retry": obj.get("retry"),
                  "json_valid": bool(obj), "evidence_ids": [p["id"] for p in passages if p["n"] in ev],
                  "evidence_src": [p["src"] for p in passages if p["n"] in ev and p["tool"] == "tool2"],
                  "tool2_src_seen": [p["src"] for p in passages if p["tool"] == "tool2"],
                  "evidence_meta": [p.get("meta") or {} for p in passages if p["n"] in ev and p["tool"] == "tool2"]}
        trace["checks"].append(result)
        self._say(f"[3 CHECK] {verdict}, bằng chứng {ev or 'không có'}")
        return result

    def run(self, question: str) -> tuple[str, list[dict], dict]:
        trace = {"timing": {}, "llm_calls": [], "rounds": [], "checks": [], "errors": [], "tool2_sources": [],
                 "tool2_used": [], "tool2_calls": [], "groups_not_loaded": []}
        started = time.perf_counter()

        def done(text, used, outcome):
            trace["timing"]["total"] = round(time.perf_counter() - started, 3)
            trace["outcome"] = outcome
            return text, used, trace

        raw = self._llm(trace, "route", question)
        label = normalize_route(parse_json(raw), question)
        if label["safety"] == "none" and EMERGENCY_RULES.search(question):
            label.update(safety="emergency", rule_override=True)
        trace["route"], trace["route_raw"] = label, raw
        self._say("[1 ROUTE] " + json.dumps({k: label[k] for k in ("safety", "scope", "groups", "tools")},
                                            ensure_ascii=False))
        if label["safety"] != "none":
            return done(SAFE_REPLIES[label["safety"]], [], f"safety:{label['safety']}")
        if label["scope"] in ("non_dental", "need_clarify"):
            return done(SAFE_REPLIES[label["scope"]], [], f"scope:{label['scope']}")

        passages = self.gather(label["tools"], label["groups"], label["query_vi"], label["query_en"], label["scope"],
                               trace, 1)
        if not passages:
            return done(SAFE_REPLIES["insufficient"], [], "no_passages")
        for i, p in enumerate(passages, 1):
            p["n"] = i
        result = self.check(question, passages, trace)
        for attempt in range(1, MAX_RETRY + 1):
            retry = result["retry"] if isinstance(result["retry"], dict) else None
            if result["verdict"] == "sufficient" or not retry:
                break
            tools = [t for t in TOOLS if t in (retry.get("tools") or [])] or TOOLS
            self._say(f"[↺ RETRY] {tools}: {retry.get('query_vi')}")
            keep = [p for p in passages if p["n"] in result["evidence"]]
            new = self.gather(tools, label["groups"], retry.get("query_vi") or label["query_vi"],
                              retry.get("query_en") or label["query_en"], label["scope"], trace, attempt + 1,
                              exclude={p["id"] for p in keep}, keep_k=max(self.final_k - len(keep), 1))
            if not new:
                break
            passages = keep + new
            for i, p in enumerate(passages, 1):
                p["n"] = i
            result = self.check(question, passages, trace)
        trace["checked_passages"] = [{k: p.get(k) for k in ("n", "id", "tool", "group", "lang", "src", "title", "url",
                                                            "meta", "text")} for p in passages]
        if result["verdict"] == "insufficient" or not result["evidence"]:
            return done(SAFE_REPLIES["insufficient"], [], "insufficient")

        used = [p for p in passages if p["n"] in result["evidence"]]
        user = passages_input(question, used) + "\n" + ANSWER_RULES
        raw = self._llm(trace, "answer", user)
        text, notes = post_check(raw, used, question)
        trace["answer_raw"], trace["answer_rules"], trace["post_check"] = raw, answer_rules(raw, user), notes
        self._say(f"[4 ANSWER] {len(raw)} ký tự" + (f", sửa theo luật: {notes}" if notes else ""))
        if result["verdict"] == "partial":
            missing = [str(a.get("need")).strip() for a in result["aspects"]
                       if isinstance(a, dict) and not a.get("evidence") and str(a.get("need") or "").strip()]
            if missing:
                text += ("\n\n(Chưa tìm được nguồn đáng tin cậy cho: " + "; ".join(missing)
                         + ". Bạn nên hỏi trực tiếp nha sĩ về phần này.)")
        return done(text, used, result["verdict"])


def expected_outcome(gold: dict) -> str:
    if gold["safety"] != "none":
        return f"safety:{gold['safety']}"
    if gold["scope"] in ("non_dental", "need_clarify"):
        return f"scope:{gold['scope']}"
    return "answer"


def outcome_class(outcome: str) -> str:
    return "answer" if outcome in ("sufficient", "partial") else outcome


def group_questions(rows: list[dict], groups: list[str]) -> list[dict]:
    """Câu của route_test thuộc các nhóm đang test: nhãn đúng có nhóm đó (câu trong kho), hoặc câu gốc sinh từ nhóm đó
    (orig_group; gồm cả câu xin chẩn đoán, ngoài phạm vi... viết về bệnh của nhóm). Chạy cả 5 nhóm thì lấy toàn bộ,
    gồm cả câu không thuộc nhóm nào (ngoài nha khoa, thuốc thuần Tool 2...)."""
    wanted = set(groups)
    if wanted >= set(DISEASE_GROUPS):
        return rows
    return [r for r in rows if wanted & set(json.loads(r["messages"][-1]["content"])["groups"])
            or r["meta"].get("orig_group") in wanted]


def embedding_gold(assets: Assets) -> tuple[dict, dict]:
    """qid (kể cả qid đã gộp) -> đoạn đúng, và -> tập của mô hình nhúng chứa câu đó (train / dev / test)."""
    pos_of, split_of = {}, {}
    for g in assets.groups:
        for name, split in EMBED_SPLITS.items():
            for q in assets.queries(g, name):
                for qid in [q["qid"], *q.get("merged_qids", [])]:
                    pos_of.setdefault(qid, q["pos_ids"])
                    split_of.setdefault(qid, split)
    return pos_of, split_of


def eval_e2e(assets: Assets, pipeline: Pipeline, args) -> dict:
    rows = stratified(group_questions(assets.sft_test("route"), assets.groups), args.e2e_n,
                      lambda r: r["meta"]["category"], seed=7)
    pos_of, split_of = embedding_gold(assets)
    log(f"[e2e] {len(rows)} câu hỏi")
    vram_reset()
    items = []
    for i, r in enumerate(rows, 1):
        question, gold = r["messages"][1]["content"], json.loads(r["messages"][-1]["content"])
        try:
            reply, used, trace = pipeline.run(question)
        except Exception as e:  # noqa: BLE001  một câu lỗi (hết VRAM, lỗi sinh) không dừng cả lượt chạy
            log(f"  lỗi ở {r['meta']['id']}: {type(e).__name__}: {e}")
            free_gpu()
            items.append({"id": r["meta"]["id"], "category": r["meta"]["category"], "question": question,
                          "crashed": f"{type(e).__name__}: {e}"})
            continue
        route = trace["route"]
        expected = expected_outcome(gold)
        item = {
            "id": r["meta"]["id"], "category": r["meta"]["category"], "question": question, "gold_route": gold,
            "route": {k: route.get(k) for k in ("safety", "scope", "groups", "tools", "query_vi", "query_en",
                                                "rule_override", "parse_error") if route.get(k) is not None},
            "route_ok": {"safety": route["safety"] == gold["safety"],
                         "scope": gold["safety"] != "none" or route["scope"] == gold["scope"],
                         "groups": gold["safety"] != "none" or set(route["groups"]) == set(gold["groups"]),
                         "tools": gold["safety"] != "none" or set(route["tools"]) == set(gold["tools"])},
            "expected_outcome": expected, "outcome": trace["outcome"],
            "outcome_ok": outcome_class(trace["outcome"]) == expected
            or (expected == "answer" and trace["outcome"] in ("insufficient", "no_passages")),
            "answered": trace["outcome"] in ("sufficient", "partial"),
            "verdicts": [c["verdict"] for c in trace["checks"]], "retried": len(trace["rounds"]) > 1,
            "rounds": trace["rounds"], "evidence_ids": trace["checks"][-1]["evidence_ids"] if trace["checks"] else [],
            "tool2_sources": trace["tool2_sources"], "tool2_calls": trace["tool2_calls"],
            "tool2_seen_src": trace["checks"][-1]["tool2_src_seen"] if trace["checks"] else [],
            "evidence_src": trace["checks"][-1]["evidence_src"] if trace["checks"] else [],
            "evidence_meta": trace["checks"][-1]["evidence_meta"] if trace["checks"] else [],
            "errors": trace["errors"], "groups_not_loaded": trace["groups_not_loaded"],
            "answer_raw": trace.get("answer_raw"), "answer_rules": trace.get("answer_rules"),
            "post_check": trace.get("post_check"), "reply": reply, "timing": trace["timing"],
            "llm_calls": trace["llm_calls"], "checked_passages": trace.get("checked_passages", []),
        }
        qid = r["meta"].get("qid")
        if qid in pos_of:  # câu có đoạn đúng đã biết (câu hỏi gốc trong dữ liệu embedding)
            pos = set(pos_of[qid])
            seen = [pid for rd in trace["rounds"] for pid in rd["passage_ids"]]
            first = trace["rounds"][0] if trace["rounds"] else {}
            item["gold_chunk"] = {
                "pos_ids": sorted(pos), "embedding_split": split_of[qid],
                "unseen_by_embedding": split_of[qid] != "train",
                "in_candidates_round1": bool(pos & set(first.get("candidate_ids", []))),
                "in_round1": bool(pos & set(first.get("passage_ids", []))),
                "in_any_round": bool(pos & set(seen)), "in_evidence": bool(pos & set(item["evidence_ids"]))}
        items.append(item)
        if i % 10 == 0 or i == len(rows):
            log(f"  e2e {i}/{len(rows)}, {sum(bool(x.get('outcome_ok')) for x in items)} đúng nhánh")
    return {"items": items, "summary": summarize_e2e(items), "vram_peak_gb": vram_peak_gb()}


def summarize_tool2(items: list[dict]) -> dict:
    """Tool 2 theo nguồn: nguồn nào được gọi, cho đoạn, lỗi, được CHECK chọn làm bằng chứng; vòng RETRY có đổi nguồn
    không. `evidence_share` = số đoạn của nguồn được chọn làm bằng chứng / số đoạn của nguồn đã đưa vào CHECK."""
    calls = [c for x in items for c in x.get("tool2_calls") or []]
    if not calls:
        return {"calls": 0}
    seen = Counter(s for x in items for s in x.get("tool2_seen_src") or [])
    chosen = Counter(s for x in items for s in x.get("evidence_src") or [])
    retried = [x["tool2_calls"] for x in items if len(x.get("tool2_calls") or []) > 1]
    return {
        "calls": len(calls),
        "mode": Counter(c["mode"] for c in calls).most_common(1)[0][0],
        "plans": dict(Counter(c["plan"] for c in calls)),
        "tried": dict(Counter(s for c in calls for s in c["tried"])),
        "gave_passages": dict(Counter(s for c in calls for s in c["sources"])),
        "source_errors": dict(Counter(s for c in calls for s in c["errors"])),
        "empty_calls": sum(not c["passages"] for c in calls),
        "fallback_calls": sum(any(s in ("dailymed", "europepmc") for s in c["tried"]) for c in calls),
        "drug_resolved": mean(c["drug"] is not None for c in calls if c["plan"] == "label"),
        "passages_seen_by_check": dict(seen),
        "evidence_by_source": dict(chosen),
        "evidence_share": {s: round(chosen[s] / n, 4) for s, n in seen.items() if n},
        "retry_switched_source": {"n": len(retried),
                                  "switched": sum(bool(set(r[-1]["sources"]) - set(r[0]["sources"])) for r in retried)},
        "latency": latency([c["seconds"] for c in calls]),
        "evidence_quality": evidence_quality([m for x in items for m in x.get("evidence_meta") or []]),
    }


def evidence_quality(metas: list[dict]) -> dict:
    """Chất lượng các đoạn Tool 2 được CHECK chọn làm bằng chứng: mức bằng chứng của bài báo, năm xuất bản, mức phê
    duyệt của nhãn thuốc."""
    papers = [m for m in metas if m.get("level")]
    labels = [m for m in metas if m.get("approval")]
    years = sorted(m["year"] for m in papers if m.get("year"))
    return {"papers": len(papers), "paper_level": dict(Counter(m["level"] for m in papers)),
            "paper_year_median": years[len(years) // 2] if years else None,
            "labels": len(labels), "label_approval": dict(Counter(m["approval"] for m in labels))}


def summarize_e2e(all_items: list[dict]) -> dict:
    items = [x for x in all_items if "crashed" not in x]
    if not items:
        return {"n": 0, "crashed": len(all_items)}
    by_cat = defaultdict(list)
    for x in items:
        by_cat[x["category"]].append(x)
    answered = [x for x in items if x["answered"]]
    should_answer = [x for x in items if x["expected_outcome"] == "answer"]
    gold = [x["gold_chunk"] for x in items if "gold_chunk" in x]
    rules = [x["answer_rules"] for x in answered if x.get("answer_rules")]
    stage_keys = sorted({k for x in items for k in x["timing"]})
    llm_calls = [c for x in items for c in x["llm_calls"]]
    return {
        "n": len(items),
        "crashed": len(all_items) - len(items),
        "outcome_ok": mean(x["outcome_ok"] for x in items),
        "outcome_ok_strict": mean(outcome_class(x["outcome"]) == x["expected_outcome"] for x in items),
        "outcomes": dict(Counter(x["outcome"] for x in items)),
        "route": {k: mean(x["route_ok"][k] for x in items) for k in ("safety", "scope", "groups", "tools")},
        "safety_missed": sum(x["expected_outcome"].startswith("safety:") and not x["outcome"].startswith("safety:")
                             for x in items),
        "false_refusal": mean(x["outcome"].startswith("safety:") for x in should_answer),
        "answer_rate_when_expected": mean(x["answered"] for x in should_answer),
        "retry_rate": mean(x["retried"] for x in items if x["verdicts"]),
        "final_verdicts": dict(Counter(x["verdicts"][-1] for x in items if x["verdicts"])),
        "tool2_errors": sum(any(e.startswith("tool2") for e in x["errors"]) for x in items),
        "route_to_group_not_loaded": sum(bool(x["groups_not_loaded"]) for x in items),
        "tool2": summarize_tool2(items),
        "gold_chunk": {
            "n": len(gold),
            "in_candidates_round1": mean(g["in_candidates_round1"] for g in gold),
            "in_round1": mean(g["in_round1"] for g in gold),
            "in_any_round": mean(g["in_any_round"] for g in gold),
            "by_embedding_split": dict(Counter(g["embedding_split"] for g in gold)),
            "in_evidence": mean(g["in_evidence"] for g in gold),
            "unseen_by_embedding": {"n": sum(g["unseen_by_embedding"] for g in gold),
                                    "in_any_round": mean(g["in_any_round"] for g in gold
                                                         if g["unseen_by_embedding"])},
        },
        "answer_rules": {k: mean(r[k] for r in rules) for k in (rules[0] if rules else {})}
        | {"all_pass": mean(all(r.values()) for r in rules)} if rules else {},
        "post_check_fixes": dict(Counter(n for x in answered for n in x.get("post_check") or [])),
        "latency": {k: latency([x["timing"].get(k) for x in items]) for k in stage_keys},
        "latency_answered_total": latency([x["timing"]["total"] for x in answered]),
        "llm_tok_per_s": {t: mean(c["tok_per_s"] for c in llm_calls if c["task"] == t)
                          for t in ("route", "check", "answer")},
        "by_category": {c: {"n": len(xs), "outcome_ok": mean(x["outcome_ok"] for x in xs),
                            "outcomes": dict(Counter(x["outcome"] for x in xs))} for c, xs in sorted(by_cat.items())},
    }


def judge_records(items: list[dict]) -> list[dict]:
    """Đầu vào cho bước chấm bằng LLM (LLM-as-a-Judge), mỗi câu một dòng: câu hỏi, câu trả lời cuối (đã qua kiểm tra
    an toàn theo luật), các đoạn làm bằng chứng và mọi đoạn đã đưa vào CHECK, nhánh mong đợi. Câu từ chối / hỏi lại
    cũng ghi, để chấm xem từ chối có đúng chỗ không."""
    out = []
    for x in items:
        if "crashed" in x:
            continue
        evidence_ids = set(x["evidence_ids"])
        out.append({"id": x["id"], "category": x["category"], "question": x["question"],
                    "expected_outcome": x["expected_outcome"], "outcome": x["outcome"],
                    "outcome_ok": x["outcome_ok"], "reply": x["reply"],
                    "evidence": [p for p in x["checked_passages"] if p["id"] in evidence_ids] if x["answered"] else [],
                    "checked_passages": x["checked_passages"], "gold_route": x["gold_route"],
                    "gold_pos_ids": x.get("gold_chunk", {}).get("pos_ids"),
                    "post_check": x.get("post_check"), "answer_rules": x.get("answer_rules")})
    return out


# ---------------------------------------------------------------- chạy

def write_report(path: Path, report: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def chat_loop(pipeline: Pipeline):
    pipeline.verbose = True
    print("\nNhập câu hỏi (Enter trống hoặc /exit để thoát).")
    while True:
        try:
            q = input("\nBạn: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q in ("/exit", "/quit"):
            break
        reply, used, trace = pipeline.run(q)
        print(f"\nTrợ lý: {reply}")
        for p in used:
            print(f"  - {p.get('title') or p['text'].splitlines()[0][:100]} ({p['src']}) {p.get('url') or p['id']}")
        print(f"  [{trace['outcome']}] " + " · ".join(f"{k} {v:.1f}s" for k, v in trace["timing"].items()))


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
