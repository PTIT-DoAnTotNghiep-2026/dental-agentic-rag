"""Bước 5: khử trùng lặp tài liệu (id, DOI, tiêu đề) và đoạn văn (nội dung giống hệt)."""
import re
from collections import defaultdict

from .clean import norm_key


def doc_rank(r: dict) -> tuple:
    """Bản được giữ khi trùng: có toàn văn > mới hơn > nhiều trích dẫn > dài hơn."""
    return (r.get("has_fulltext", False), str(r.get("year", "")), r.get("cited_by", 0),
            sum(len(s["text"]) for s in r["sections"]))


def dedup_docs(docs: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Gom bài trùng theo id, DOI (bỏ hậu tố .pubN của các bản cập nhật Cochrane) và tiêu đề chuẩn hóa.
    Bản được giữ nhận nhãn nhóm của mọi bản trùng."""
    parent = list(range(len(docs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict[str, int] = {}
    for i, r in enumerate(docs):
        doi = re.sub(r"\.pub\d+$", "", (r.get("doi") or "").lower())
        for key in (f"id:{r['id']}", f"doi:{doi}" if doi else "", f"title:{r['source']}:{norm_key(r['title'])}"):
            if not key:
                continue
            if key in seen:
                parent[find(i)] = find(seen[key])
            else:
                seen[key] = i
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
