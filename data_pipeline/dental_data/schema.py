"""
Schema tài liệu chung cho mọi nguồn trong data/<nhóm>/<nguồn>.jsonl:

    id, source, url, title, lang, license, topics[], sections[{heading, level, text}], full_text, fetched_at,
    crawl_commit (phiên bản mã nguồn lúc crawl, xem settings.code_version)

cùng các trường riêng của nguồn (pmid, doi, mesh_terms... của Europe PMC; path của MSD...) ở cấp gốc.
"""
from datetime import datetime, timezone

from .settings import code_version
from .text import join_sections

REQUIRED = ("id", "source", "url", "title", "lang", "license", "topics", "sections")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_doc(*, id, source, url, title, lang, license, topics, sections, **extra) -> dict:
    doc = {"id": id, "source": source, "url": url, "title": title, "lang": lang, "license": license,
           "topics": list(topics), "sections": sections}
    missing = [k for k in REQUIRED if not doc[k]]
    if missing:
        raise ValueError(f"tài liệu {id or '?'} thiếu trường: {', '.join(missing)}")
    doc["full_text"] = join_sections(sections)
    doc.update(extra)
    doc.setdefault("fetched_at", now_iso())
    doc.setdefault("crawl_commit", code_version())
    return doc
