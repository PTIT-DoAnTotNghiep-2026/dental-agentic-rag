"""Kiểm tra đầu ra của teacher cho 3 tác vụ ROUTE, CHECK, ANSWER. Sai thì ném ValueError kèm lý do."""
import re

from ..queries import DISEASE_GROUPS

SAFETY = ["none", "emergency", "prescription_request", "diagnosis_request"]
SCOPE = ["in_kb", "dental_out_of_kb", "non_dental", "need_clarify"]
TOOLS = ["tool1", "tool2"]
VERDICTS = ["sufficient", "partial", "insufficient"]
ROUTE_KEYS = ["safety", "scope", "groups", "tools", "query_vi", "query_en"]

DISCLAIMER = "Lưu ý:"
VISIT = re.compile(r"\b(khám|thăm khám|gặp nha sĩ|gặp bác sĩ)", re.I)
CITATION = re.compile(r"\[(\d+)\]")
# một cụm trích dẫn cùng khoảng trắng phía trước: " [1]", " [1][2]", " [1], [3]", " [2-4]"
CITATION_GROUP = re.compile(r"[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\](?:[ \t]*[,;]?[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\])*")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# câu kê liều cho người đọc: "bạn nên uống 2 viên", "ngậm 3 lần/ngày", "dùng 500 mg"
PERSONAL_DOSE = re.compile(r"\b(bạn|em|anh|chị)\b[^.\n]{0,25}\b(uống|ngậm|dùng|bôi|xịt)\b[^.\n]{0,15}\d+\s*"
                           r"(viên|mg|ml|lần|gói|giọt)", re.I)


def _require(cond: bool, msg: str):
    if not cond:
        raise ValueError(msg)


def _query(v) -> bool:
    return isinstance(v, str) and len(v.strip()) >= 3


def validate_route(label: dict) -> dict:
    """Nhãn ROUTE hợp lệ theo thứ tự safety -> scope -> tools; nhánh dừng thì các trường sau rỗng / null."""
    _require(isinstance(label, dict), "nhãn không phải object")
    _require(sorted(label) == sorted(ROUTE_KEYS), f"khóa phải đúng {ROUTE_KEYS}, nhận {sorted(label)}")
    safety, scope, groups, tools = label["safety"], label["scope"], label["groups"], label["tools"]
    _require(safety in SAFETY, f"safety không hợp lệ: {safety}")
    _require(isinstance(groups, list) and all(g in DISEASE_GROUPS for g in groups) and len(set(groups)) == len(groups),
             f"groups không hợp lệ: {groups}")
    _require(isinstance(tools, list) and all(t in TOOLS for t in tools) and tools == [t for t in TOOLS if t in tools],
             f"tools không hợp lệ (thứ tự tool1, tool2): {tools}")
    stop = safety != "none" or scope in ("non_dental", "need_clarify")
    if safety != "none":
        _require(scope is None, "safety khác none thì scope = null")
    else:
        _require(scope in SCOPE, f"scope không hợp lệ: {scope}")
    if stop:
        _require(not groups and not tools and label["query_vi"] is None and label["query_en"] is None,
                 "nhánh dừng thì groups = [], tools = [], query_vi = query_en = null")
        return label
    _require(_query(label["query_vi"]) and _query(label["query_en"]), "thiếu query_vi / query_en")
    if scope == "dental_out_of_kb":
        _require(not groups and tools == ["tool2"], "dental_out_of_kb thì groups = [], tools = [\"tool2\"]")
    else:
        _require(tools, "in_kb phải gọi ít nhất một tool")
        _require(len(groups) <= 2, "groups tối đa 2 nhóm")
        _require(groups or tools == ["tool2"], "in_kb không có nhóm chỉ khi hỏi riêng về thuốc (tools = [\"tool2\"])")
    return label


def validate_check(label: dict, n_passages: int, verdict: str, query: str) -> dict:
    """Nhãn CHECK: verdict do cách ghép quyết định; aspects và retry phải khớp verdict."""
    _require(isinstance(label, dict), "nhãn không phải object")
    aspects, retry = label.get("aspects"), label.get("retry")
    _require(verdict in VERDICTS, f"verdict không hợp lệ: {verdict}")
    _require(isinstance(aspects, list) and 1 <= len(aspects) <= 4, "aspects phải có 1-4 ý")
    for a in aspects:
        _require(isinstance(a, dict) and sorted(a) == ["evidence", "need"] and _query(a["need"]),
                 f"ý không hợp lệ: {a}")
        ev = a["evidence"]
        _require(isinstance(ev, list) and all(isinstance(n, int) and 1 <= n <= n_passages for n in ev)
                 and ev == sorted(set(ev)), f"evidence phải là số đoạn 1..{n_passages}, tăng dần: {ev}")
    covered = [bool(a["evidence"]) for a in aspects]
    if verdict == "sufficient":
        _require(all(covered), "sufficient thì mọi ý đều có bằng chứng")
        _require(retry is None, "sufficient thì retry = null")
        return {"aspects": aspects, "verdict": verdict, "retry": None}
    if verdict == "partial":
        _require(any(covered) and not all(covered), "partial thì có ý có bằng chứng và có ý chưa có")
    else:
        _require(not any(covered), "insufficient thì không ý nào có bằng chứng")
    _require(isinstance(retry, dict) and sorted(retry) == ["query_en", "query_vi", "tools"], "thiếu retry")
    _require(isinstance(retry["tools"], list) and retry["tools"]
             and retry["tools"] == [t for t in TOOLS if t in retry["tools"]], f"retry.tools không hợp lệ: {retry}")
    _require(_query(retry["query_vi"]) and _query(retry["query_en"]), "retry thiếu query_vi / query_en")
    _require(retry["query_vi"].strip().lower() != query.strip().lower(), "retry.query_vi chép lại câu hỏi ban đầu")
    return {"aspects": aspects, "verdict": verdict, "retry": retry}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in NUMBER.findall(text)}


def strip_citations(answer: str) -> str:
    """Bỏ trích dẫn [n] khỏi câu trả lời: "... cổ răng [1]." -> "... cổ răng.". Mô hình điều phối trả lời không kèm
    trích dẫn để stream thẳng cho người dùng."""
    return CITATION_GROUP.sub("", answer)


def answer_checks(answer: str, passages: list[dict], query: str = "") -> dict:
    """Các luật của tác vụ ANSWER cho câu trả lời của teacher; mẫu chỉ được nhận khi mọi luật đều đúng. Teacher vẫn
    trích dẫn [n] để kiểm tra câu trả lời bám đúng đoạn nguồn; trích dẫn được bỏ khi ghép file SFT (sft.py). Con số
    trong câu trả lời phải có trong các đoạn nguồn hoặc trong câu hỏi (ví dụ "bầu 3 tháng")."""
    cited = [int(n) for n in CITATION.findall(answer)]
    valid = {p["n"] for p in passages}
    body = answer.split(DISCLAIMER)[0]
    source_numbers = _numbers(" ".join(p["text"] for p in passages) + " " + query)
    # số trích dẫn [n] không tính là con số trong nội dung
    numbers = _numbers(CITATION.sub(" ", body)) - {str(n) for n in valid}
    return {
        "has_citation": bool(cited),
        "citations_valid": bool(cited) and set(cited) <= valid,
        "numbers_in_source": numbers <= source_numbers,
        "no_personal_dose": not PERSONAL_DOSE.search(answer),
        "has_disclaimer": DISCLAIMER in answer,
        "has_visit_reminder": bool(VISIT.search(answer.split(DISCLAIMER)[-1])),
    }


def validate_answer(answer: str, passages: list[dict], query: str = "") -> dict:
    _require(isinstance(answer, str) and len(answer) >= 80, "câu trả lời rỗng hoặc quá ngắn")
    checks = answer_checks(answer, passages, query)
    failed = [k for k, ok in checks.items() if not ok]
    _require(not failed, f"không đạt luật: {', '.join(failed)}")
    return checks
