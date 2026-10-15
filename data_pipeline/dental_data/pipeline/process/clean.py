"""Bước 1-2: chuẩn hóa văn bản, làm sạch riêng của từng nguồn, bỏ mục không mang tri thức chuyên môn.

Luật làm sạch riêng của một nguồn (bỏ trích dẫn, dòng rác...) nằm trong hàm clean_text của module nguồn
(dental_data/sources/<nguồn>.py), không nằm ở đây. Module nguồn cũng có thể khai báo PROCESS_SKIP_HEADINGS /
PROCESS_METHOD_HEADINGS (regex so với từng cấp heading, chữ thường) để bổ sung cho hai mẫu chung dưới đây."""
import html
import re
import unicodedata
from collections import Counter

from ...sources import REGISTRY

# Mục không mang tri thức chuyên môn (khớp với bất kỳ cấp nào trong đường dẫn heading, chữ thường)
SKIP_HEADINGS = re.compile(
    r"^(tài liệu tham khảo|tham khảo)|\breferences?\b|acknowledg|funding|conflicts? of interest|competing interest"
    r"|author.? contribution|contributor information|data availability|institutional review board"
    r"|informed consent|\bethic|declaration|supplementary|abbreviation|footnote")
# Phương pháp tìm kiếm / chọn bài của systematic review: nhiễu cho hỏi-đáp lâm sàng (tắt bằng keep_methods)
METHOD_HEADINGS = re.compile(
    r"^(\d+(\.\d+)*\.?\s*)?(methods?|methodology|materials? and methods?|search strategy|literature search"
    r"|eligibility criteria|study selection|data extraction|data collection|risk of bias|quality assessment"
    r"|statistical analysis|selection criteria|search methods)$")

ZERO_WIDTH = re.compile(r"[​-‏⁠﻿­]")  # zero-width, dấu định hướng LTR/RTL, soft hyphen
BULLET = re.compile(r"^\s*[–—•▪●◦·*]\s+", re.M)
INLINE_TAG = re.compile(r"</?(?:i|b|em|strong|sup|sub|u)>", re.I)
# dòng bản quyền ảnh/video (MSD), hàng bảng rỗng "- |"
JUNK_LINE = re.compile(r"^(©.*|[-|+\s]*)$")


def normalize(text: str) -> str:
    """Chuẩn hóa chung: Unicode NFC (dấu tiếng Việt dựng sẵn), ký tự ẩn, khoảng trắng, gạch đầu dòng."""
    text = unicodedata.normalize("NFC", text or "")
    text = ZERO_WIDTH.sub("", html.unescape(text)).replace("\xa0", " ")
    text = BULLET.sub("- ", INLINE_TAG.sub("", text))
    lines = (re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n"))
    return "\n".join(ln for ln in lines if not JUNK_LINE.match(ln))


def norm_key(s: str) -> str:
    """Khóa so sánh: chữ thường, bỏ dấu câu (so tiêu đề, khử trùng lặp)."""
    return re.sub(r"\W+", " ", unicodedata.normalize("NFC", s or "").lower()).strip()


def prepare(r: dict) -> dict:
    r = dict(r)
    r["title"] = normalize(r["title"]).rstrip(".")
    r["topics"] = list(r.get("topics") or [])
    return r


def heading_paths(sections: list[dict]) -> list[dict]:
    """Đảm bảo mọi mục mang đường dẫn heading đầy đủ (QĐ 3108, Europe PMC đã có sẵn ' > ')."""
    stack: dict[int, str] = {}
    out = []
    for s in sections:
        h, lvl = normalize(s["heading"]), s["level"]
        stack = {k: v for k, v in stack.items() if k < lvl}
        if " > " not in h and lvl > 2:
            h = " > ".join([stack[k] for k in sorted(stack) if k >= 2] + [h])
        stack[lvl] = h.split(" > ")[-1]
        out.append({**s, "heading": h})
    return out

def remove_duplicate_sentences(text: str) -> str:
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        sents = re.split(r"(?<=[.!?;])\s+", line)
        dedup_sents = []
        prev = ""
        for s in sents:
            s_clean = s.strip()
            if s_clean and s_clean.lower() != prev.lower():
                dedup_sents.append(s_clean)
                prev = s_clean
        cleaned_lines.append(" ".join(dedup_sents))
    return "\n".join(cleaned_lines)

def clean_sections(r: dict, keep_methods: bool, stats: Counter) -> list[dict]:
    out = []
    module = REGISTRY.get(r["source"])
    source_clean = getattr(module, "clean_text", None)
    skip = [p for p in (SKIP_HEADINGS, getattr(module, "PROCESS_SKIP_HEADINGS", None)) if p]
    methods = [p for p in (METHOD_HEADINGS, getattr(module, "PROCESS_METHOD_HEADINGS", None)) if p]
    for s in heading_paths(r["sections"]):
        text = normalize(s["text"])
        if source_clean:
            text = source_clean(text)
        segs = [x.strip() for x in s["heading"].split(" > ")]
        low = [x.lower() for x in segs]
        if not text:
            stats["mục rỗng"] += 1
            continue
        if any(p.search(x) for p in skip for x in low):
            stats["mục tham khảo / hành chính"] += 1
            continue
        if not keep_methods and r["source"] == "europepmc" and any(p.match(x) for p in methods for x in low):
            stats["mục phương pháp (Europe PMC)"] += 1
            continue
        # tiêu đề bài nằm ở trường title; tên mục cụt kiểu "M", "I" của một số bài IMRaD bỏ khỏi đường dẫn
        if s["level"] == 1 and norm_key(segs[0]) == norm_key(r["title"]):
            segs = []
        segs = [x for x in segs if len(x) > 1]
        out.append({"heading": " > ".join(segs), "level": s["level"], "text": text})
    return out
