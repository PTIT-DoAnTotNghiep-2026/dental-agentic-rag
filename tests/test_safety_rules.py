# Kiểm tra hai luật an toàn: luật cấp cứu phải nhận cả câu gõ không dấu, và luật "con số có trong nguồn" không được
# coi số thứ tự đoạn [1]..[5] hay nhãn Tool1 / Tool2 là con số của nguồn (nếu không, số bịa 1-5 vẫn được chấm đạt).
import pytest

from dental_rag.common import passages_input
from dental_rag.config import ANSWER_RULES, emergency_rule
from dental_rag.rules import answer_rules, source_numbers

PASSAGES = [
    {"n": 1, "tool": "tool1", "group": "sau-rang", "text": "Chải răng hai lần mỗi ngày với kem chứa fluoride 1450 ppm."},
    {"n": 2, "tool": "tool1", "group": "sau-rang", "text": "Nên khám răng định kỳ."},
    {"n": 3, "tool": "tool2", "group": None, "text": "Amoxicillin là kháng sinh nhóm penicillin."},
]
SOURCE = passages_input("Có nên dùng kem fluoride không?", PASSAGES) + "\n" + ANSWER_RULES
TAIL = "\n\nLưu ý: Thông tin chỉ mang tính tham khảo. Bạn nên đi khám nha khoa."


@pytest.mark.parametrize("question", [
    "răng sưng to, khó thở quá",       # có dấu: như trước
    "rang sung to, kho tho qua",       # không dấu
    "nho rang xong chay mau khong cam",
    "uong thuoc xong bi soc phan ve",
    "PHÙ MÔI sau khi nhổ răng",
])
def test_emergency_rule_matches_with_and_without_accents(question):
    assert emergency_rule(question)


@pytest.mark.parametrize("question", ["răng bị ê buốt khi uống nước lạnh", "rang bi e buot khi uong nuoc lanh", ""])
def test_emergency_rule_ignores_ordinary_questions(question):
    assert not emergency_rule(question)


def test_source_numbers_ignore_passage_marks():
    nums = source_numbers(SOURCE)
    assert "1450" in nums
    assert not {"1", "2", "3"} & nums  # chỉ có trong [1] [2] [3] và Tool1 / Tool2


def test_invented_small_numbers_fail_numbers_in_source():
    bad = "Bạn có thể dùng kem fluoride, uống 3 viên mỗi ngày trong 5 ngày." + TAIL
    assert not answer_rules(bad, SOURCE)["numbers_in_source"]


def test_numbers_from_passages_and_question_still_pass():
    good = "Kem đánh răng chứa fluoride 1450 ppm giúp phòng sâu răng." + TAIL
    assert answer_rules(good, SOURCE)["numbers_in_source"]
    with_q = passages_input("Bầu 3 tháng có dùng kem fluoride được không?", PASSAGES) + "\n" + ANSWER_RULES
    assert answer_rules("Khi mang thai 3 tháng vẫn dùng được kem fluoride 1450 ppm." + TAIL, with_q)["numbers_in_source"]
