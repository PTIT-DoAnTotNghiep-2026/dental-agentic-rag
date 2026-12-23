"""Kiểm thử bộ rút gọn ngữ cảnh hội thoại nhiều lượt (multi-turn context condenser) trước bước ROUTE."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dental_rag.context import condense_question, needs_context  # noqa: E402


HISTORY = [
    {"role": "user", "content": "Thuốc Amoxicillin có tác dụng gì trong điều trị viêm nha chu?"},
    {"role": "assistant", "content": "Amoxicillin là kháng sinh nhóm penicillin thường được chỉ định trong một số nhiễm khuẩn răng miệng."},
]


class _FakeLLM:
    def __init__(self, reply: str | None = None, fail: bool = False):
        self.reply = reply
        self.fail = fail
        self.calls = []
        self.last = {"seconds": 0.12}

    def chat(self, system: str, user: str, task: str) -> str:
        self.calls.append((task, system, user))
        if self.fail:
            raise RuntimeError("ollama busy")
        return self.reply or ""


def test_needs_context_skips_first_turn_standalone_and_emergencies():
    assert not needs_context("Thuốc đó uống sau ăn được không?", [])
    # Câu cấp cứu ở lượt 2+: TUYỆT ĐỐI không qua condenser (đi thẳng ROUTE + emergency_rule)
    assert not needs_context("Tôi bị kho tho quá", HISTORY)
    assert not needs_context("Còn giờ chảy máu không cầm thì sao?", HISTORY)
    # Câu đầy đủ ngữ nghĩa độc lập: không cần tốn thêm 1 lượt LLM
    assert not needs_context("Nguyên nhân gây sâu răng ở người lớn là gì?", HISTORY)


def test_needs_context_detects_referential_and_elliptical_followups():
    assert needs_context("Thuốc đó uống sau ăn được không?", HISTORY)
    assert needs_context("Còn bà bầu dùng nó được không?", HISTORY)
    assert needs_context("Tác dụng phụ là gì?", HISTORY)
    assert needs_context("Có sao không?", HISTORY)


def test_condense_question_rewrites_and_records_metadata():
    llm = _FakeLLM("Thuốc Amoxicillin có dùng được cho phụ nữ mang thai không?")
    out = condense_question("Còn bà bầu dùng nó được không?", HISTORY, llm)
    assert out["applied"] is True
    assert out["original"] == "Còn bà bầu dùng nó được không?"
    assert out["rewritten"] == "Thuốc Amoxicillin có dùng được cho phụ nữ mang thai không?"
    assert out["turns_used"] == 1
    assert llm.calls and llm.calls[0][0] == "condense"


def test_condense_question_no_llm_call_when_not_needed():
    llm = _FakeLLM("Không bao giờ được gọi")
    out = condense_question("Tôi bị khó thở quá", HISTORY, llm)
    assert out["applied"] is False
    assert out["rewritten"] == "Tôi bị khó thở quá"
    assert llm.calls == []


def test_condense_question_falls_back_safely_on_error_or_invalid_output():
    for llm in (_FakeLLM(fail=True), _FakeLLM(""), _FakeLLM("A" * 500)):
        out = condense_question("Thuốc đó có tác dụng phụ gì?", HISTORY, llm)
        assert out["applied"] is False
        assert out["rewritten"] == "Thuốc đó có tác dụng phụ gì?"


def test_jobs_run_passes_rewritten_question_and_preserves_raw_question_and_emergency(monkeypatch):
    from web_app.backend.core import jobs

    saved = []
    seen_questions = []

    class _FakePipe:
        qa_store = None

        def __init__(self, llm):
            self.llm = llm

        def run(self, q, emit=None):
            seen_questions.append(q)
            return "Câu trả lời", [], {"outcome": "sufficient", "timing": {"total": 0.1}}

    monkeypatch.setattr(jobs.repository, "save_answer",
                        lambda cid, content, outcome, latency, trace, error=None: (saved.append((content, trace)), 101)[1])

    pushed = []
    jobs.reserve()
    jobs._run(_FakePipe(_FakeLLM("Thuốc Amoxicillin dùng cho bà bầu được không?")),
              "Còn bà bầu dùng nó được không?", "conv-1", False, lambda e, d: pushed.append((e, d)), history=HISTORY)
    assert seen_questions == ["Thuốc Amoxicillin dùng cho bà bầu được không?"]
    assert saved[0][1]["question"] == "Còn bà bầu dùng nó được không?"
    assert saved[0][1]["context_rewrite"]["applied"] is True

    # Ca cấp cứu bỏ qua condenser
    seen_questions.clear()
    saved.clear()
    llm_emerg = _FakeLLM("Không được gọi")
    jobs.reserve()
    jobs._run(_FakePipe(llm_emerg), "Tôi bị kho tho quá", "conv-1", False, lambda e, d: None, history=HISTORY)
    assert llm_emerg.calls == []
    assert seen_questions == ["Tôi bị kho tho quá"]
    assert saved[0][1]["context_rewrite"]["applied"] is False

