"""Mô hình nhúng bge-m3 và vector chunk lưu trên đĩa."""

import json
import time
from pathlib import Path

import numpy as np

from .config import BASE_EMBED_REPO, PASSAGE_MAX_LEN, QUERY_MAX_LEN
from .common import normalize, read_jsonl, text_hash, torch_mod
from .assets import Assets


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
