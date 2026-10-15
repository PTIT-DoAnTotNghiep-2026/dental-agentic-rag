"""Bước 6-7: chia tài liệu thành đoạn (chunk) theo mục, chọn đoạn của bài Europe PMC toàn văn.

Mỗi đoạn có `passage` = tiêu đề bài + tên mục + nội dung: chuỗi được embed (khi fine-tune và khi RAG chạy thật), để đoạn
đứng riêng vẫn đủ ngữ cảnh. `max_chars` áp cho cả `passage`."""
import hashlib
import re
from collections import Counter

from ...topics import count_hits, match_topics, ordered

SENT_END = re.compile(r"(?<=[.!?;])\s+")
# chữ viết tắt kết thúc bằng dấu chấm nhưng không kết thúc câu (so chữ thường)
ABBREVIATIONS = {"e.g.", "i.e.", "al.", "vs.", "fig.", "figs.", "tab.", "no.", "approx.", "ca.", "cf.", "dr.", "st.",
                 "spp.", "sp.", "ths.", "ts.", "bs.", "pgs.", "gs."}
INITIAL = re.compile(r"^\(?[A-Z]\.$")  # chữ cái hoa đơn lẻ: tên chi viết tắt "S. mutans", tên người viết tắt


def _no_break(word: str, nxt: str) -> bool:
    if word.endswith(";"):
        return nxt.isdigit()  # dãy số liệu trong ngoặc: "(2.22; 1.45-2.99)"
    if not word.endswith("."):
        return False
    return (word.lower().lstrip("(") in ABBREVIATIONS or bool(INITIAL.match(word))
            or nxt.islower() or nxt.isdigit())


def split_sentences(para: str) -> list[str]:
    """Tách câu tại . ! ? ; trừ sau chữ viết tắt ("S. mutans", "et al.", "e.g.", "Fig."), khi sau dấu chấm là chữ
    thường / chữ số và khi sau dấu ";" là chữ số."""
    out, start = [], 0
    for m in SENT_END.finditer(para):
        before = para[start:m.start()].split()
        if before and _no_break(before[-1], para[m.end():m.end() + 1]):
            continue
        out.append(para[start:m.start()])
        start = m.end()
    out.append(para[start:])
    return [s for s in out if s]


def split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """Cắt văn bản dài theo đoạn -> câu -> khoảng trắng; đoạn sau lặp lại ~overlap ký tự cuối đoạn trước."""
    units = []
    for para in text.split("\n"):
        if len(para) <= max_chars:
            units.append(para)
            continue
        for sent in split_sentences(para):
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
            while tail and tail[0][:1].islower():  # phần chồng lấn không bắt đầu giữa câu (mảnh sau dấu ";")
                tail.pop(0)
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


def render(group: list[tuple[list[str], str]]) -> tuple[str, str]:
    """Nhóm mục -> (heading chung, nội dung); ghi tên mục con vào nội dung khi gộp nhiều mục."""
    paths = [p for p, _ in group]
    prefix = common_prefix(paths)
    body = []
    for (path, text), prev in zip(group, [None] + paths[:-1]):
        rel = path[len(prefix):]
        if rel and rel != (prev or [])[len(prefix):]:
            body.append(" > ".join(rel))
        body.append(text)
    heading = " > ".join(prefix) or " / ".join(dict.fromkeys(p[0] for p in paths if p))
    return heading, "\n".join(body)


def _cut(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[:n - 1].rstrip() + "…" if n > 1 else ""


def passage_header(title: str, heading: str, room: int) -> str:
    """Tiêu đề bài + tên mục (bỏ tên mục nếu rỗng hoặc trùng tiêu đề), rút gọn cho vừa `room` ký tự."""
    has_heading = bool(heading) and heading != title
    header = f"{title}\n{heading}" if has_heading else title
    if len(header) <= room:
        return header
    title = _cut(title, room)
    rest = room - len(title) - 1
    return f"{title}\n{_cut(heading, rest)}" if has_heading and rest >= 8 else title


def chunk_doc(r: dict, topics, max_chars: int, min_chars: int, overlap: int) -> list[dict]:
    # phần đầu (tiêu đề bài + tên mục) chiếm tối đa 1/4 max_chars; phần còn lại là ngân sách cho nội dung đoạn
    longest = max((len(s["heading"]) for s in r["sections"]), default=0)
    reserve = min(len(r["title"]) + longest + 2, max_chars // 4)
    budget = max_chars - reserve

    # tách mục dài trước, rồi gộp các mục ngắn liền nhau (ưu tiên gộp trong cùng mục cha); kích thước tính cả tên mục
    # con được ghi vào nội dung
    parts = []
    for s in r["sections"]:
        path = s["heading"].split(" > ") if s["heading"] else []
        parts += [(path, p) for p in split_long(s["text"], budget, overlap)]

    def size(group):
        return len(render(group)[1])

    groups, buf = [], []
    for path, text in parts:
        same_parent = buf and path[:1] == buf[0][0][:1]
        if buf and (size(buf + [(path, text)]) > budget or (not same_parent and size(buf) >= min_chars)):
            groups.append(buf)
            buf = []
        buf.append((path, text))
    if buf:
        # phần dư quá ngắn ở cuối bài: gộp vào nhóm trước nếu vẫn vừa ngân sách
        if groups and size(buf) < min_chars and size(groups[-1] + buf) <= budget:
            groups[-1] += buf
        else:
            groups.append(buf)

    disease_group = r.get("disease_group") or (r["topics"][0] if r.get("topics") else "nhung_benh_chung")

    chunks = []
    for g in groups:
        heading, text = render(g)
        embed_text = f"{r['title']} > {heading}\n{text}" if heading else f"{r['title']}\n{text}"
        passage = f"{passage_header(r['title'], heading, reserve - 1)}\n{text}"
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
            "passage": passage,
            "passage_chars": len(passage),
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
