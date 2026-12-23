"""Tool 1: tìm kiếm lai (vector + BM25, gộp RRF) trên kho của từng nhóm bệnh, tách theo ngôn ngữ."""

import time
from collections import OrderedDict

from .config import BASE, CANDIDATES, LANGS, LANG_RRF_WEIGHTS, TOOL1_TOP_K
from .common import free_gpu, log, trim
from .assets import Assets
from .embedding import Embedder, corpus_vectors
from .kb_quality import is_unverified_diy_remedy, source_priority_weight
from .search import Bm25, dense_search, rrf


def build_langs(docs: list[dict], mat=None) -> dict:
    """Chia kho một nhóm theo ngôn ngữ, giữ thứ tự của `docs`: id, chỉ mục BM25 và (nếu có) ma trận vector."""
    langs = {}
    for lang in LANGS:
        rows = [i for i, d in enumerate(docs) if d["lang"] == lang]
        if rows:
            langs[lang] = {"ids": [docs[i]["id"] for i in rows],
                           "bm25": Bm25([(docs[i]["id"], docs[i]["text"]) for i in rows])}
            if mat is not None:
                langs[lang]["mat"] = mat[rows]
    return langs


class Retriever:
    """Tool 1, tách ngôn ngữ: query_vi tìm trên đoạn tiếng Việt, query_en trên đoạn tiếng Anh; mỗi ngôn ngữ một danh
    sách vector và một danh sách BM25, cả 4 danh sách gộp bằng RRF. Nhiều nhóm thì lấy xen kẽ kết quả từng nhóm cho đủ
    top_k. Mô hình nhúng của nhóm nạp khi cần, giữ tối đa `keep` mô hình."""

    def __init__(self, assets: Assets, device: str, top_k: int = TOOL1_TOP_K, keep: int = 1, use_ft: bool = True,
                 embedder=None, use_v2_scoring: bool = True):
        self.assets, self.device, self.top_k, self.keep, self.use_ft = assets, device, top_k, keep, use_ft
        self.use_v2_scoring = use_v2_scoring
        # hàm tạo mô hình nhúng (path, device); mặc định là Embedder của bge-m3
        self.make_embedder = embedder or Embedder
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
            self._embedders[model] = self.make_embedder(self.assets.embed_path(model), self.device)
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
                    holder["e"] = self.make_embedder(self.assets.embed_path(model), encode_device or self.device)
                return holder["e"]

            mat, _ = corpus_vectors(self.assets, model, docs, factory)
            holder.clear()
            free_gpu()
            self._groups[group] = {"docs": {d["id"]: d for d in docs}, "langs": build_langs(docs, mat), "model": model}
        return self._groups[group]

    def _dense(self, group: str, lang: str, vec, k: int) -> list[str]:
        """Danh sách vector của nhóm, một ngôn ngữ: k đoạn có cosine cao nhất."""
        sub = self._groups[group]["langs"][lang]
        return dense_search(sub["mat"], sub["ids"], vec, k)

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
            lists, weights = [], []
            for lang, v in zip(langs, vecs):
                w = LANG_RRF_WEIGHTS.get(lang, 1.0) if self.use_v2_scoring else 1.0
                lists.append(self._dense(g, lang, v, CANDIDATES))
                weights.append(w)
                lists.append(idx["langs"][lang]["bm25"].search(by_lang[lang], CANDIDATES))
                weights.append(w)
            if self.use_v2_scoring:
                seen_ids = {cid for lst in lists for cid in lst}
                boosts = {cid: source_priority_weight(idx["docs"][cid]["source"])
                          for cid in seen_ids if cid in idx["docs"]}
                per_group.append((g, rrf(lists, weights=weights, source_boosts=boosts)))
            else:
                per_group.append((g, rrf(lists)))
        picked, seen = [], set()
        for i in range(max((len(f) for _, f in per_group), default=0)):
            for g, fused in per_group:
                if i < len(fused) and fused[i][0] not in seen and len(picked) < top_k:
                    cid = fused[i][0]
                    d = self._groups[g]["docs"][cid]
                    if self.use_v2_scoring and is_unverified_diy_remedy(d["text"], d["source"]):
                        seen.add(cid)
                        continue
                    seen.add(cid)
                    picked.append({"id": d["id"], "tool": "tool1", "group": g, "lang": d["lang"], "src": d["source"],
                                   "title": d["title"], "url": d["url"], "text": trim(d["text"])})
            if len(picked) >= top_k:
                break
        return picked
