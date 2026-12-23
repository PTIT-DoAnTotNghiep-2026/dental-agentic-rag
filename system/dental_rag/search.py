"""BM25, tìm vector chính xác và gộp danh sách bằng Reciprocal Rank Fusion."""

import math
import re
import unicodedata
from collections import Counter, defaultdict

import numpy as np

from .config import RRF_K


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


def rrf(lists: list[list[str]], weights: list[float] | None = None,
        source_boosts: dict[str, float] | None = None) -> list[tuple[str, float]]:
    scores: dict[str, float] = defaultdict(float)
    w_list = weights if weights is not None else [1.0] * len(lists)
    for ranked, weight in zip(lists, w_list):
        for rank, doc_id in enumerate(ranked, 1):
            scores[doc_id] += weight / (RRF_K + rank)
    if source_boosts:
        for doc_id in list(scores):
            scores[doc_id] *= source_boosts.get(doc_id, 1.0)
    return sorted(scores.items(), key=lambda x: -x[1])


def dense_search(mat: np.ndarray, ids: list[str], vec: np.ndarray, k: int) -> list[str]:
    if not ids:
        return []
    scores = mat @ vec
    top = np.argpartition(-scores, min(k, len(ids) - 1))[:k]
    return [ids[i] for i in top[np.argsort(-scores[top])]]
