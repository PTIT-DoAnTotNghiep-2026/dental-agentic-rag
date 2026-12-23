"""Lớp 3 — Phân tầng nguồn tri thức (Tier 1–4) & Bộ lọc mẹo dân gian chưa kiểm chứng (DIY folk remedies).

Phân tầng độ tin cậy cho 12 nguồn kho nội bộ (và các nguồn API Tool 2):
- Tier 4 (cao nhất): hướng dẫn chuẩn của Bộ Y tế / nguồn chính thống quốc tế (`qd3108`, `msd`, `nidcr`, `medlineplus`,
  cùng nhãn thuốc FDA `openfda`, `dailymed`, `medlineplus_connect`).
- Tier 3: tạp chí khoa học / bài báo bình duyệt (`europepmc`, `tapchiyhoctphcm`, `pubmed`, `statpearls`).
- Tier 2: bệnh viện chuyên khoa Răng Hàm Mặt (`rhm-trunguong`, `rhm-tphcm`, `benhvienranghammatdn`).
- Tier 1: cổng thông tin sức khỏe phổ thông (`vinmec`, `tamanh`, `suckhoedoisong`).

Bộ lọc mẹo dân gian DIY (giấm táo, oxy già tự pha, tinh dầu tự pha, đắp tỏi/lá/thảo dược, baking soda + chanh...)
CHỈ chặn các đoạn khuyến khích áp dụng ở nguồn Tier 1, đồng thời giữ nguyên:
- toàn bộ nguồn Tier 2–4 (để không mất các phân tích chuyên môn hoặc cảnh báo lâm sàng về mẹo dân gian);
- các đoạn ngay ở Tier 1 nếu ngữ cảnh câu đang cảnh báo không nên dùng / nêu tác hại của mẹo đó.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from .config import SENTENCE_END, SOURCE_PRIORITY_WEIGHTS

# 12 nguồn kho nội bộ + các nguồn Tool 2 -> hạng Tier 1..4 (4 là cao nhất)
SOURCE_TIERS: dict[str, int] = {
    # Tier 4: Hướng dẫn lâm sàng chuẩn / cơ quan y tế chính thống
    "qd3108": 4,
    "msd": 4,
    "nidcr": 4,
    "medlineplus": 4,
    "openfda": 4,
    "dailymed": 4,
    "medlineplus_connect": 4,
    # Tier 3: Tài liệu khoa học bình duyệt
    "europepmc": 3,
    "tapchiyhoctphcm": 3,
    "pubmed": 3,
    "statpearls": 3,
    # Tier 2: Bệnh viện chuyên khoa Răng Hàm Mặt
    "rhm-trunguong": 2,
    "rhm-tphcm": 2,
    "benhvienranghammatdn": 2,
    # Tier 1: Cổng thông tin sức khỏe phổ thông (áp dụng lọc mẹo dân gian DIY)
    "vinmec": 1,
    "tamanh": 1,
    "suckhoedoisong": 1,
}

# Mẹo dân gian / tự pha chưa được kiểm chứng lâm sàng trong nha khoa (giấm táo, oxy già tự pha, tinh dầu tự pha,
# đắp tỏi/lá/gừng/trầu/đinh hương/nghệ, baking soda + chanh, súc miệng rượu...)
DIY_FOLK_REMEDY_RE = re.compile(
    r"\bgiấm táo\b"
    r"|\b(?:pha loãng|tự pha|súc miệng|ngậm|chấm|bôi)[^.\n]{0,40}?\boxy già\b"
    r"|\boxy già\b[^.\n]{0,35}?(?:pha loãng|súc miệng|ngậm|tại nhà|làm trắng)"
    r"|\b(?:tự pha|pha|súc miệng|nhỏ|bôi|chấm|dùng thêm|dùng)[^.\n]{0,45}?\btinh dầu\b"
    r"|\bnước súc miệng\b[^.\n]{0,30}?\btinh dầu\b"
    r"|\btinh dầu\b[^.\n]{0,35}?(?:bạc hà|tràm trà|đinh hương|sả|quế|oải hương|thì là)[^.\n]{0,45}?(?:súc miệng|bôi|chấm|ngậm|tại nhà|giảm|trị|thơm)"
    r"|\bđắp\s+(?:tỏi|lá\s+\w+|gừng|trầu|lá trầu|đinh hương|nghệ|hành|muối|chanh)\b"
    r"|\b(?:nhai|ngậm|giã)\s+(?:tỏi|lá trầu|lá ổi|gừng tươi|đinh hương)\b[^.\n]{0,35}?(?:trị|chữa|giảm đau|giảm nhức|tại nhà)"
    r"|\bbaking soda\b[^.\n]{0,35}?(?:chanh|nước cốt chanh|giấm)"
    r"|\b(?:chanh|nước cốt chanh)\b[^.\n]{0,35}?\bbaking soda\b",
    re.I,
)

# Ngữ cảnh cảnh báo / phản đối mẹo dân gian trong cùng câu -> giữ lại để phục vụ cảnh báo an toàn
_CAUTION_AGAINST_RE = re.compile(
    r"\b(?:không nên|tránh|tuyệt đối không|không khuyến cáo|không tự ý|không được|"
    r"gây mòn men|gây bỏng|bỏng niêm mạc|tổn thương niêm mạc|kích ứng mô mềm|nguy hại|tác hại)\b",
    re.I,
)


def source_tier(source: str | None) -> int:
    """Trả hạng Tier 1..4 của nguồn (mặc định 2 nếu là nguồn lạ không thuộc cổng thông tin phổ thông)."""
    return SOURCE_TIERS.get(str(source or "").strip().lower(), 2)


def source_priority_weight(source: str | None) -> float:
    """Trọng số ưu tiên nguồn đồng bộ với `config.SOURCE_PRIORITY_WEIGHTS`."""
    return SOURCE_PRIORITY_WEIGHTS.get(str(source or "").strip().lower(), 1.0)


def is_unverified_diy_remedy(text: str | None, source: str | None) -> bool:
    """True nếu đoạn đến từ nguồn Tier 1 và chứa hướng dẫn mẹo dân gian DIY chưa kiểm chứng (không phải câu cảnh báo)."""
    if source_tier(source) != 1 or not text:
        return False
    norm = unicodedata.normalize("NFC", text)
    if not DIY_FOLK_REMEDY_RE.search(norm):
        return False
    for sent in SENTENCE_END.split(norm):
        if DIY_FOLK_REMEDY_RE.search(sent) and not _CAUTION_AGAINST_RE.search(sent):
            return True
    return False


def filter_passages_quality(passages: list[dict]) -> tuple[list[dict], list[dict]]:
    """Tách danh sách đoạn thành (giữ lại, bị chặn bởi bộ lọc mẹo DIY Tier 1)."""
    kept, dropped = [], []
    for p in passages:
        src = p.get("source") if "source" in p else p.get("src")
        if is_unverified_diy_remedy(p.get("text"), src):
            dropped.append(p)
        else:
            kept.append(p)
    return kept, dropped


def audit_corpus_quality(chunk_dir: Path) -> dict:
    """Kiểm toán toàn bộ kho `<chunk_dir>/*/chunks.jsonl` theo Tier 1–4 và số đoạn DIY bị chặn."""
    by_tier = Counter()
    by_source = Counter()
    dropped_by_source = Counter()
    dropped_ids: list[str] = []
    seen: set[str] = set()
    for path in sorted(Path(chunk_dir).glob("*/chunks.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            cid = c["id"]
            if cid in seen:
                continue
            seen.add(cid)
            src = c.get("source") or "unknown"
            by_source[src] += 1
            by_tier[source_tier(src)] += 1
            if is_unverified_diy_remedy(c.get("text"), src):
                dropped_by_source[src] += 1
                dropped_ids.append(cid)
    return {
        "unique_chunks": len(seen),
        "by_tier": {f"tier_{k}": by_tier[k] for k in sorted(by_tier)},
        "by_source": dict(by_source),
        "dropped_diy_total": len(dropped_ids),
        "dropped_diy_by_source": dict(dropped_by_source),
        "dropped_diy_ids": dropped_ids,
    }
