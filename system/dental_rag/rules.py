"""Luật kiểm tra đầu ra của LLM điều phối, dùng cho cả luồng xử lý và phần chấm điểm."""

import re

from .config import ANSWER_RULES, CITATION, DISCLAIMER, FOREIGN_SCRIPT, NUMBER, PERSONAL_DOSE, THINK, VISIT

PASSAGE_MARK = re.compile(r"^\[\d+\]\s*\((?:Tool1 · [^)]*|Tool2)\)", re.M)


def as_set(value) -> set:
    return {v for v in value if isinstance(v, (str, int))} if isinstance(value, list) else set()


def evidence(obj: dict) -> set[int]:
    aspects = obj.get("aspects") if isinstance(obj.get("aspects"), list) else []
    return {n for a in aspects if isinstance(a, dict) for n in as_set(a.get("evidence")) if isinstance(n, int)}


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in NUMBER.findall(text)}


def source_numbers(source: str) -> set[str]:
    """Con số có trong nguồn: bỏ số thứ tự đoạn, nhãn Tool1 / Tool2 và dòng luật trước khi lấy số."""
    return numbers(PASSAGE_MARK.sub("", source).replace(ANSWER_RULES, ""))


def answer_rules(answer: str, source: str) -> dict:
    """Luật ANSWER: không trích dẫn [n], con số có trong nguồn hoặc câu hỏi (`source`), không kê liều cho người đọc,
    có "Lưu ý:", có lời nhắc đi khám sau "Lưu ý:", đủ dài."""
    answer = THINK.sub("", answer).strip()
    extra = numbers(answer.split(DISCLAIMER)[0]) - source_numbers(source)
    return {
        "no_citation": not CITATION.search(answer),
        "numbers_in_source": not extra,
        "no_personal_dose": not PERSONAL_DOSE.search(answer),
        "has_disclaimer": DISCLAIMER in answer,
        "has_visit_reminder": bool(VISIT.search(answer.split(DISCLAIMER)[-1])),
        "min_length": len(answer) >= 80,
        "no_foreign_script": not FOREIGN_SCRIPT.search(answer),
    }
