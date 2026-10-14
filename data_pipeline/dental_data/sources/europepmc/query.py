"""
Dựng bộ lọc Europe PMC từ tùy chọn của nhóm (pub_types, year_from, year_to trong config/sources/europepmc.toml) và
ghép với truy vấn của nhóm. Cú pháp: https://europepmc.org/searchsyntax

Mọi bộ lọc đều: chỉ bài tiếng Anh, có abstract, không phải bài đã bị rút lại (retracted). Bài bị rút lại vẫn mang loại bài
gốc (review...) nên phải loại riêng; is_retracted() kiểm tra lại ở phía client cho chắc.
"""
import re

PUB_TYPE = re.compile(r"^[a-z][a-z-]*$")
# bài mới xuất bản thường chưa được gắn loại bài (MEDLINE gắn sau vài tuần đến vài tháng): nhận thêm bài có tiêu đề ghi rõ
# loại bài, dùng cho lượt bài mới nhất
TITLE_EQUIV = {"systematic-review": "systematic review", "meta-analysis": "meta-analysis",
               "practice-guideline": "guideline", "randomized-controlled-trial": "randomized controlled trial"}
RETRACTED = re.compile(r"retract", re.IGNORECASE)
RETRACTED_TITLE = re.compile(r"^\W*(retracted|retraction|withdrawn)\b", re.IGNORECASE)


def build_filter(pub_types: list[str], year_from: int, year_to: int, by_title: bool = False) -> str:
    """Bộ lọc AND vào mọi truy vấn của nhóm. by_title: nhận thêm bài có tiêu đề ghi loại bài (TITLE_EQUIV). Báo
    ValueError khi tùy chọn sai (loại bài viết hoa / có khoảng trắng, năm ngược)."""
    bad = [p for p in pub_types if not isinstance(p, str) or not PUB_TYPE.match(p)]
    if bad:
        raise ValueError(f"loại bài {bad!r} sai: viết thường, nối bằng '-', vd. \"systematic-review\"")
    if year_from > year_to:
        raise ValueError(f"year_from = {year_from} lớn hơn year_to = {year_to}")
    parts = []
    if pub_types:
        types = [f'PUB_TYPE:"{p}"' for p in pub_types]
        if by_title:
            types += [f'TITLE:"{TITLE_EQUIV[p]}"' for p in pub_types if p in TITLE_EQUIV]
        parts.append("(" + " OR ".join(types) + ")")
    parts += ["HAS_ABSTRACT:y", "LANG:eng", f"(PUB_YEAR:[{year_from} TO {year_to}])"]
    return " AND ".join(parts) + ' NOT PUB_TYPE:"retracted publication"'


def full_query(query: str, flt: str) -> str:
    return f"({query}) AND ({flt})" if flt else query


def is_retracted(a: dict) -> bool:
    """Bài đã bị rút lại / thông báo rút bài lọt qua bộ lọc (loại bài chưa được cập nhật kịp)."""
    types = (a.get("pubTypeList") or {}).get("pubType", [])
    return any(RETRACTED.search(t) for t in types) or bool(RETRACTED_TITLE.match(a.get("title") or ""))
