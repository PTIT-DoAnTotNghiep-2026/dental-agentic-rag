"""Kết quả tìm kiếm Europe PMC (resultType=core) -> tham số cho make_doc: tiêu đề, abstract tách mục, metadata."""
from bs4 import BeautifulSoup

from ...text import clean, html_text

NAME = "europepmc"


def plain(s: str | None) -> str:
    """Chuỗi HTML -> văn bản; một số tiêu đề bị escape hai lần ("&lt;i&gt;H. pylori&lt;/i&gt;") nên đọc thêm một lần."""
    t = html_text(s)
    return html_text(t) if "<" in t and ">" in t else t


def abstract_sections(a: dict) -> list[dict]:
    """Tách abstract có cấu trúc (<h4>Background</h4>...) thành các mục "Abstract > <tiêu đề>"."""
    soup = BeautifulSoup(a.get("abstractText") or "", "lxml")
    heads = soup.find_all("h4")
    if not heads:
        txt = html_text(a.get("abstractText"))
        return [{"heading": "Abstract", "level": 2, "text": txt}] if txt else []
    out = []
    lead = clean(" ".join(s.get_text(" ") if hasattr(s, "get_text") else str(s) for s in heads[0].previous_siblings))
    if lead:  # đoạn trước tiêu đề đầu tiên
        out.append({"heading": "Abstract", "level": 2, "text": lead})
    for h in heads:
        parts = []
        for sib in h.next_siblings:
            if getattr(sib, "name", None) == "h4":
                break
            parts.append(sib.get_text(" ") if hasattr(sib, "get_text") else str(sib))
        txt = clean(" ".join(parts))
        if txt:
            out.append({"heading": f"Abstract > {clean(h.get_text(' '))}", "level": 2, "text": txt})
    return out


def abstract_text(sections: list[dict]) -> str:
    return " ".join(s["text"] for s in sections if s["heading"].startswith("Abstract"))


def to_record(a: dict, topic_ids: list[str], query: str) -> dict:
    """Kết quả tìm kiếm -> tham số cho make_doc (sections = tiêu đề + abstract; toàn văn thêm sau)."""
    mesh = [m.get("descriptorName", "") for m in (a.get("meshHeadingList") or {}).get("meshHeading", [])]
    title = plain(a.get("title"))
    src = a.get("source", "MED")
    return {
        "id": f"epmc-{src}-{a.get('id')}",
        "source": NAME,
        "url": f"https://europepmc.org/article/{src}/{a.get('id')}",
        "title": title,
        "lang": "en",
        "license": a.get("license", "") or "abstract - bản quyền nhà xuất bản",
        "topics": list(topic_ids),
        "sections": [{"heading": title, "level": 1, "text": ""}] + abstract_sections(a),
        "has_fulltext": False,
        "pmid": a.get("pmid", ""),
        "pmcid": a.get("pmcid", ""),
        "doi": a.get("doi", ""),
        "journal": ((a.get("journalInfo") or {}).get("journal") or {}).get("title", ""),
        "year": a.get("pubYear", ""),
        "authors": a.get("authorString", ""),
        "publication_types": (a.get("pubTypeList") or {}).get("pubType", []),
        "mesh_terms": [m for m in mesh if m],
        "keywords": (a.get("keywordList") or {}).get("keyword", []),
        "is_open_access": a.get("isOpenAccess") == "Y",
        "cited_by": a.get("citedByCount", 0),
        "query": query,
    }
