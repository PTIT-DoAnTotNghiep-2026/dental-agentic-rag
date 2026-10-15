"""Bước 6-7: chia tài liệu thành đoạn (chunk) theo mục, chọn đoạn của bài Europe PMC toàn văn."""
import hashlib
import re
from collections import Counter

from ...topics import count_hits, match_topics, ordered


def split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """Cắt văn bản dài theo đoạn -> câu -> khoảng trắng; đoạn sau lặp lại ~overlap ký tự cuối đoạn trước."""
    units = []
    for para in text.split("\n"):
        if len(para) <= max_chars:
            units.append(para)
            continue
        for sent in re.split(r"(?<=[.!?;])\s+", para):
            while len(sent) > max_chars:
                cut = sent.rfind(" ", 0, max_chars)
                cut = cut if cut > max_chars // 2 else max_chars
                units.append(sent[:cut])
                sent = sent[cut:].strip()
            units.append(sent)
    pieces, cur = [], []
    for u in units:
        if cur and len("\n".join(cur + [u])) > max_chars:
            pieces.append("\n".join(cur))
            tail = []
            for prev in reversed(cur):  # mang các câu cuối sang đoạn sau làm phần chồng lấn
                if len(" ".join([prev] + tail)) > overlap:
                    break
                tail.insert(0, prev)
            cur = tail if len("\n".join(tail + [u])) <= max_chars else []
        cur.append(u)
    if cur:
        pieces.append("\n".join(cur))
    return pieces


def common_prefix(paths: list[list[str]]) -> list[str]:
    out = []
    for segs in zip(*paths):
        if any(s != segs[0] for s in segs):
            break
        out.append(segs[0])
    return out


def chunk_doc(r: dict, topics, max_chars: int, min_chars: int, overlap: int) -> list[dict]:
    # tách mục dài trước, rồi gộp các mục ngắn liền nhau (ưu tiên gộp trong cùng mục cha)
    parts = []
    for s in r["sections"]:
        path = s["heading"].split(" > ") if s["heading"] else []
        parts += [(path, p) for p in split_long(s["text"], max_chars, overlap)]

    groups, buf = [], []
    for path, text in parts:
        size = sum(len(t) for _, t in buf)
        same_parent = buf and path[:1] == buf[0][0][:1]
        if buf and (size + len(text) > max_chars or (not same_parent and size >= min_chars)):
            groups.append(buf)
            buf = []
        buf.append((path, text))
    if buf:
        # phần dư quá ngắn ở cuối bài: gộp vào nhóm trước nếu không vượt quá nhiều giới hạn
        if groups and sum(len(t) for _, t in buf) < min_chars \
                and sum(len(t) for _, t in groups[-1] + buf) <= max_chars * 1.25:
            groups[-1] += buf
        else:
            groups.append(buf)

    disease_group = r.get("disease_group") or (r["topics"][0] if r.get("topics") else "nhung_benh_chung")

    chunks = []
    for g in groups:
        paths = [p for p, _ in g]
        prefix = common_prefix(paths)
        body = []
        for (path, text), prev in zip(g, [None] + paths[:-1]):
            rel = path[len(prefix):]
            if rel and rel != (prev or [])[len(prefix):]:  # ghi tên mục con khi gộp nhiều mục
                body.append(" > ".join(rel))
            body.append(text)
        heading = " > ".join(prefix) or " / ".join(dict.fromkeys(p[0] for p in paths if p))
        text = "\n".join(body)
        embed_text = f"{r['title']} > {heading}\n{text}" if heading else f"{r['title']}\n{text}"
        chunks.append({
            "id": f"{r['id']}#{len(chunks):03d}",
            "doc_id": r["id"],
            "disease_group": disease_group,
            "source": r["source"],
            "url": r["url"],
            "lang": r["lang"],
            "license": r["license"],
            # nhãn tài liệu ∪ nhóm được nhắc tới trong chính đoạn (vd. đoạn về ê buốt trong bài sâu răng)
            "topics": ordered(r["topics"] + match_topics(f"{heading}\n{text}", topics), topics),
            "title": r["title"],
            "heading": heading,
            "text": text,
            "embed_text": embed_text,
            "chars": len(text),
            # khóa ổn định theo nội dung: không đổi khi chạy lại nếu nội dung đoạn không đổi
            "hash": hashlib.sha1(text.encode("utf-8")).hexdigest()[:16],
        })
    return chunks


def select_chunks(r: dict, chunks: list[dict], topics, max_chunks: int, stats: Counter) -> list[dict]:
    """Europe PMC toàn văn:
    - tiêu đề không khớp nhóm nào: bỏ đoạn thân bài không nhắc tới nhóm nào (bài về hút thuốc chỉ có vài đoạn nói về
      viêm quanh răng);
    - bài dài hơn max_chunks đoạn: giữ abstract rồi tới các đoạn nhắc nhóm nhiều nhất, để một bài không lấn át kho.
    Các đoạn giữ lại theo thứ tự trong bài; id giữ nguyên số thứ tự gốc."""
    if r["source"] != "europepmc" or not r.get("has_fulltext"):
        return chunks

    def is_abstract(c):
        return c["heading"].startswith("Abstract")

    def hits(c):
        return sum(count_hits(f"{c['heading']}\n{c['text']}", t) for t in topics)

    if not match_topics(r["title"], topics):
        kept = [c for c in chunks if is_abstract(c) or hits(c)]
        stats["đoạn không nhắc nhóm nào (bài tiêu đề lạc đề)"] += len(chunks) - len(kept)
        chunks = kept
    if max_chunks and len(chunks) > max_chunks:
        best = sorted(range(len(chunks)), key=lambda i: (not is_abstract(chunks[i]), -hits(chunks[i]), i))[:max_chunks]
        stats[f"đoạn vượt giới hạn {max_chunks} đoạn/bài"] += len(chunks) - max_chunks
        chunks = [chunks[i] for i in sorted(best)]
    return chunks
