"""Ghép bản ghi trung gian (raw/) thành file SFT dạng `messages`: mỗi dòng là một lần gọi mô hình, 3 tác vụ trộn chung.
System prompt lấy nguyên văn từ prompts/system_*.txt, nên đổi prompt hay schema chỉ cần chạy lại, không gán nhãn lại."""
import json
import random

from .kinds import PROMPTS, tag
from .schema import ROUTE_KEYS, strip_citations

ANSWER_RULES = "Luật: chỉ dùng thông tin trong các đoạn; thông số thuốc chỉ lấy từ Tool 2; không kê liều cá nhân."
SEED = 13


def system_prompts() -> dict[str, str]:
    return {task: (PROMPTS / f"system_{task}.txt").read_text(encoding="utf-8").strip()
            for task in ("route", "check", "answer")}


def route_input(row: dict) -> str:
    """Chỉ câu hỏi hiện tại: hệ thống không dùng lịch sử hội thoại (tài liệu đặc tả, mục Tác vụ A)."""
    return row["query"]


def passages_input(query: str, passages: list[dict]) -> str:
    return "\n".join([f"Câu hỏi: {query}"] + [f"[{p['n']}] {tag(p)} {p['text']}" for p in passages])


def _dump(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _sample(system: str, user: str, assistant: str, task: str, row: dict) -> dict:
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user},
                         {"role": "assistant", "content": assistant}],
            "meta": {"task": task, "id": row["id"], "kind": row["kind"], "generator": row.get("generator")}}


def to_samples(row: dict, systems: dict[str, str]) -> list[dict]:
    task = row["task"]
    if task == "route":
        label = {k: row["label"][k] for k in ROUTE_KEYS}
        return [_sample(systems["route"], route_input(row), _dump(label), "route", row)]
    out = []
    if task != "answer":
        out.append(_sample(systems["check"], passages_input(row["query"], row["passages"]), _dump(row["label"]),
                           "check", row))
    if row.get("answer"):
        # ANSWER chỉ nhận các đoạn đã được CHECK xác nhận là bằng chứng, giữ nguyên số thứ tự như ở bước CHECK
        used = row["passages"]
        if task != "answer":
            evidence = {n for a in row["label"]["aspects"] for n in a["evidence"]}
            used = [p for p in used if p["n"] in evidence]
        user = passages_input(row["query"], used) + "\n" + ANSWER_RULES
        # câu trả lời của teacher có trích dẫn [n] (để kiểm tra lúc nhập); mô hình học trả lời không trích dẫn
        out.append(_sample(systems["answer"], user, strip_citations(row["answer"]), "answer", row))
    return out


def build(rows: list[dict]) -> list[dict]:
    systems = system_prompts()
    samples = [s for r in rows for s in to_samples(r, systems)]
    random.Random(SEED).shuffle(samples)
    return samples
