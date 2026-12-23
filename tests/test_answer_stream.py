"""Bộ lọc chữ đang sinh của web app: bỏ [n], không lộ câu kê liều, phần đã gửi chỉ nối thêm."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # package web_app; dental_rag được cài bằng pip install -e system
    sys.path.insert(0, str(ROOT))

from web_app.backend.core.answer_stream import AnswerStream  # noqa: E402


def shown(chunks: list[str]) -> tuple[str, list[str]]:
    """Mô phỏng phía trình duyệt: nối delta, thay khi reset. Trả chữ hiển thị cuối và mọi trạng thái trung gian."""
    s, text, states = AnswerStream(), "", []
    for c in chunks:
        out = s.feed(c)
        if out:
            kind, value = out
            text = text + value if kind == "delta" else value
            states.append(text)
    return text, states


def tokens(text: str, size: int = 3) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


def test_streams_words_and_strips_citations():
    final, states = shown(tokens("Ê buốt răng do mòn men [1]. Ngà răng lộ ra [2, 3] khi tụt lợi."))
    assert final == "Ê buốt răng do mòn men. Ngà răng lộ ra khi tụt lợi."
    assert len(states) > 3  # hiện dần, không phải một lần
    assert all("[" not in s for s in states)


def test_never_shows_personal_dose():
    raw = "Ê buốt thường do mòn men. Bạn nên uống 2 viên ibuprofen mỗi ngày. Hãy đi khám nha sĩ."
    final, states = shown(tokens(raw))
    assert all("2 viên" not in s and "ibuprofen" not in s for s in states)
    assert final.startswith("Ê buốt thường do mòn men.") and final.endswith("Hãy đi khám nha sĩ.")


def test_sentence_with_pronoun_is_released_when_safe():
    final, _ = shown(tokens("Bạn nên chải răng nhẹ nhàng. Dùng bàn chải lông mềm."))
    assert final == "Bạn nên chải răng nhẹ nhàng. Dùng bàn chải lông mềm."


def test_never_shows_non_pronoun_personal_dose_variants():
    cases = [
        ("Ê buốt do mòn men. Nên uống 500mg amoxicillin 3 lần/ngày. Hãy đi khám.", "500mg"),
        ("Đau răng kéo dài. Nhỏ 2 giọt vào chỗ đau. Cần gặp nha sĩ.", "2 giọt"),
        ("Trẻ bị đau răng. Liều cho trẻ là 5 ml. Nên đưa bé đi khám.", "5 ml"),
        ("Viêm lợi nhẹ. Mỗi ngày uống 2 viên ibuprofen. Hãy khám răng.", "ibuprofen"),
        ("Đau răng. Nên uống 0.5 ml amoxicillin. Hãy đi khám.", "0.5"),
        ("Đau răng. Nên uống 1.5 viên ibuprofen. Hãy đi khám.", "1.5"),
        ("Đau răng.\n- Nhỏ 2 giọt vào chỗ đau.\nHãy đi khám.", "2 giọt"),
    ]
    for raw, forbidden in cases:
        final, states = shown(tokens(raw, size=3))
        assert all(forbidden not in s for s in states), f"leaked {forbidden!r} in {states}"
        assert forbidden not in final


def test_safe_advice_without_dose_still_released():
    final, _ = shown(tokens("Nên đánh răng 2 lần/ngày. Dùng bàn chải lông mềm."))
    assert final == "Nên đánh răng 2 lần/ngày. Dùng bàn chải lông mềm."


def test_stream_strips_foreign_script_characters():
    final, states = shown(tokens("Viêm lợi do mảng bám 牙菌斑 gây ra. Nên vệ sinh kỹ."))
    assert all("牙" not in s and "菌" not in s and "斑" not in s for s in states)
    assert "Viêm lợi do mảng bám" in final and "gây ra." in final

