"""Trích xuất danh mục nguồn tham khảo sạch cho người dùng cuối.

Chỉ hiển thị nhãn tổ chức/tài liệu dễ hiểu (không lộ chunk_id, slug nội bộ, điểm số, hay các trường trace).
"""

import re

SOURCE_DISPLAY_LABELS = {
    "qd3108": "Hướng dẫn Bộ Y tế",
    "msd": "Cẩm nang MSD",
    "nidcr": "Viện Nha khoa Quốc gia Hoa Kỳ (NIDCR)",
    "medlineplus": "NIH MedlinePlus",
    "medlineplus_connect": "NIH MedlinePlus",
    "openfda": "Cục Quản lý Dược phẩm Hoa Kỳ (openFDA)",
    "dailymed": "NIH DailyMed",
    "pubmed": "Thư viện Y khoa PubMed",
    "europepmc": "Thư viện Y sinh quốc tế",
    "statpearls": "StatPearls (NCBI)",
    "vinmec": "Hệ thống Y tế Vinmec",
    "tamanh": "BV Đa khoa Tâm Anh",
    "rhm-trunguong": "BV Răng Hàm Mặt Trung ương",
    "rhm-tphcm": "BV Răng Hàm Mặt TP.HCM",
    "benhvienranghammatdn": "BV Răng Hàm Mặt Đà Nẵng",
    "suckhoedoisong": "Báo Sức khỏe & Đời sống",
    "tapchiyhoctphcm": "Tạp chí Y học TP.HCM",
}

_INTERNAL_MARKERS = (
    "passage", "verdict", "query_vi", "query_en", "qd3108", "msd-hoi-mieng", "evidence", "europepmc",
    "outcome", "trace",
)


def _contains_internal_marker(text: str | None) -> bool:
    if not text:
        return False
    low = text.lower()
    return any(m in low for m in _INTERNAL_MARKERS)


def _clean_title(title: str | None) -> str | None:
    if not title or not isinstance(title, str):
        return None
    t = " ".join(title.split()).strip()
    if not t:
        return None
    # Làm sạch tiêu đề nếu vô tình chứa mã slug nội bộ (vd. "qd3108")
    t = re.sub(r"\bqd3108\b", "QĐ 3108", t, flags=re.I)
    if _contains_internal_marker(t):
        return None
    return t if len(t) <= 160 else t[:159].rstrip() + "…"


def _clean_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    u = url.strip()
    if not (u.startswith("https://") or u.startswith("http://")):
        return None
    if _contains_internal_marker(u):
        return None
    return u


def _is_answered_outcome(outcome: str | None) -> bool:
    if not outcome:
        return False
    return outcome in ("sufficient", "partial") or outcome.startswith("qa_store:")


def build_public_references(used: list[dict] | None, outcome: str | None) -> list[dict]:
    """Trả danh sách nguồn tham khảo rút gọn [{label, title, url}] đã khử trùng và lọc sạch khóa nội bộ."""
    if not used or not _is_answered_outcome(outcome):
        return []
    out: list[dict] = []
    seen: set[tuple[str, str | None, str | None]] = set()
    for p in used:
        if not isinstance(p, dict):
            continue
        src = str(p.get("src") or "").strip().lower()
        label = SOURCE_DISPLAY_LABELS.get(src, "Tài liệu y khoa tham khảo")
        title = _clean_title(p.get("title"))
        url = _clean_url(p.get("url"))
        key = (label, title, url)
        if key in seen:
            continue
        seen.add(key)
        out.append({"label": label, "title": title, "url": url})
    return out
