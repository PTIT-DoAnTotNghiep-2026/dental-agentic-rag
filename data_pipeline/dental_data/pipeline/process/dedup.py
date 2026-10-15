"""Bước 5: khử trùng lặp tài liệu (id, DOI, tiêu đề + nội dung) và đoạn văn (nội dung giống hệt)."""
import itertools
import re
from collections import defaultdict

from .clean import norm_key

# Cùng tiêu đề chỉ là trùng khi nội dung gần giống (Jaccard trên shingle 5 từ). Đo trên kho: bản đồng xuất bản
# (J Clin Periodontol / J Periodontol) 0,86-1,0; bài khác nhau cùng tiêu đề ("Halitosis" 2003 / 2014 / 2021) và các phiên
# bản sửa đổi <= 0,75.
TITLE_DUP_MIN_SIMILARITY = 0.8


def doc_rank(r: dict) -> tuple:
    """Bản được giữ khi trùng: có toàn văn > mới hơn > nhiều trích dẫn > dài hơn."""
    return (r.get("has_fulltext", False), str(r.get("year", "")), r.get("cited_by", 0),
            sum(len(s["text"]) for s in r["sections"]))


def _shingles(r: dict) -> set[str]:
    words = re.findall(r"\w+", " ".join(s["text"] for s in r["sections"]).lower())
    return {" ".join(words[i:i + 5]) for i in range(max(1, len(words) - 4))}


def _similarity(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def dedup_docs(docs: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Gom bài trùng theo id, DOI (bỏ hậu tố .pubN của các bản cập nhật Cochrane), và theo tiêu đề chuẩn hóa trong cùng
    nguồn khi nội dung giống nhau ít nhất TITLE_DUP_MIN_SIMILARITY. Bản được giữ nhận nhãn nhóm của mọi bản trùng."""
    parent = list(range(len(docs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict[str, int] = {}
    same_title = defaultdict(list)
    for i, r in enumerate(docs):
        doi = re.sub(r"\.pub\d+$", "", (r.get("doi") or "").lower())
        for key in (f"id:{r['id']}", f"doi:{doi}" if doi else ""):
            if not key:
                continue
            if key in seen:
                parent[find(i)] = find(seen[key])
            else:
                seen[key] = i
        same_title[f"{r['source']}:{norm_key(r['title'])}"].append(i)
    shingles = {}
    for idx in same_title.values():
        for i, j in itertools.combinations(idx, 2):
            if find(i) == find(j):
                continue
            for k in (i, j):
                if k not in shingles:
                    shingles[k] = _shingles(docs[k])
            if _similarity(shingles[i], shingles[j]) >= TITLE_DUP_MIN_SIMILARITY:
                parent[find(j)] = find(i)
    groups = defaultdict(list)
    for i in range(len(docs)):
        groups[find(i)].append(docs[i])
    kept, dropped = [], []
    for g in groups.values():
        best = max(g, key=doc_rank)
        best["topics"] = list(dict.fromkeys(t for r in g for t in r["topics"]))
        kept.append(best)
        dropped += [(r, f"trùng với {best['id']}") for r in g if r is not best]
    order = {id(r): i for i, r in enumerate(docs)}
    kept.sort(key=lambda r: order[id(r)])
    return kept, dropped


def dedup_chunks(chunks: list[dict]) -> tuple[list[dict], int]:
    """Cùng một đoạn văn ở nhiều bài (vd. abstract đăng lại): giữ lần xuất hiện đầu tiên, tức bài của nguồn đứng trước
    trong thứ tự ưu tiên. Trả về (đoạn giữ lại, số đoạn bỏ)."""
    kept, seen = [], set()
    for c in chunks:
        key = norm_key(c["text"])
        if key not in seen:
            seen.add(key)
            kept.append(c)
    return kept, len(chunks) - len(kept)
