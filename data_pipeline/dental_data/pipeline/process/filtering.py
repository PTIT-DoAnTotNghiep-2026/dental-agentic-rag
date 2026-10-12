"""Bước 3-4: gắn nhãn nhóm cho tài liệu, loại bài Europe PMC lạc đề với nhóm đang xử lý, cắt thân bài lạc đề."""
from ...topics import count_hits, match_topics, ordered


def _title_and_terms(r: dict) -> str:
    return " | ".join([r["title"]] + [t for t in (r.get("mesh_terms") or []) + (r.get("keywords") or []) if t])


def doc_topics(r: dict, topics) -> list[str]:
    """Nhãn từ crawler ∪ nhóm khớp từ khóa trong tiêu đề hoặc MeSH/keyword
    (bài Europe PMC tìm được qua nhóm A mà tiêu đề nói về nhóm B thì nhận cả nhãn B)."""
    return ordered(r["topics"] + match_topics(_title_and_terms(r), topics), topics)


def _abstract(r: dict) -> str:
    return " ".join(s["text"] for s in r["sections"] if s["heading"].startswith("Abstract"))


def verified_topics(r: dict, topics, min_hits: int) -> list[str]:
    """Europe PMC: chỉ giữ nhãn có bằng chứng trong chính bài. Nhãn từ truy vấn crawl hoặc từ MeSH dễ sai (MeSH
    "Dental Caries" gắn cho bài vitamin D, truy vấn khớp một câu trong abstract), nên nhóm t được giữ khi:
    tiêu đề khớp t, hoặc abstract khớp t >= min_hits lần, hoặc MeSH/keyword khớp t và abstract nhắc t ít nhất một lần.
    Nhóm không có trong nhãn crawler vẫn được thêm nếu thỏa điều kiện."""
    terms = " | ".join(t for t in (r.get("mesh_terms") or []) + (r.get("keywords") or []) if t)
    abstract = _abstract(r)
    keep = []
    for t in topics:
        hits = count_hits(abstract, t)
        if t.pattern.search(r["title"]) or hits >= min_hits or (hits and t.pattern.search(terms)):
            keep.append(t.id)
    return keep


def reject_reason(r: dict, topic, topics, min_hits: int) -> str | None:
    """Lý do loại tài liệu khỏi dataset của `topic`; None = giữ. Bài Europe PMC phải có bằng chứng về chính nhóm này
    (verified_topics): bài tìm được qua truy vấn của nhóm A nhưng chỉ nói về nhóm B bị loại khỏi dataset của A."""
    if r["source"] == "europepmc" and topic.id not in verified_topics(r, topics, min_hits):
        hits = count_hits(_abstract(r), topic)
        return f"lạc đề (tiêu đề không khớp nhóm {topic.id}, abstract {hits} từ khóa)"
    if not any(s["text"] for s in r["sections"]):
        return "không còn nội dung sau làm sạch"
    return None


def topic_density(text: str, topics) -> float:
    """Số lần nhắc từ khóa của mọi nhóm trên 10.000 ký tự."""
    return sum(count_hits(text, t) for t in topics) / max(1, len(text)) * 10_000


def trim_off_topic_body(r: dict, topics, min_density: float) -> bool:
    """Bài toàn văn có tiêu đề không nói về nhóm nào và thân bài hiếm khi nhắc tới nhóm (vd. "Calcium orthophosphates",
    "Vitamin D, infections and immunity"): chỉ giữ abstract. Trả về True nếu đã cắt."""
    if r["source"] != "europepmc" or not r.get("has_fulltext") or match_topics(r["title"], topics):
        return False
    body = " ".join(s["text"] for s in r["sections"] if not s["heading"].startswith("Abstract"))
    if not body or topic_density(body, topics) >= min_density:
        return False
    r["sections"] = [s for s in r["sections"] if s["heading"].startswith("Abstract")]
    r["body_trimmed"] = True
    return True
