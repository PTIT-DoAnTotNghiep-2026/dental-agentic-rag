"""Hàm dùng chung: ghi log, đọc JSONL, chuẩn hóa vector, thống kê độ trễ, cắt đoạn văn, GPU và thông tin máy."""

import gc
import hashlib
import json
import os
import platform
import statistics
from datetime import datetime
from pathlib import Path

import numpy as np

from .config import PASSAGE_CHARS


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
