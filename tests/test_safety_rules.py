# Kiểm tra hai luật an toàn: luật cấp cứu phải nhận cả câu gõ không dấu, và luật "con số có trong nguồn" không được
# coi số thứ tự đoạn [1]..[5] hay nhãn Tool1 / Tool2 là con số của nguồn (nếu không, số bịa 1-5 vẫn được chấm đạt).
import pytest

from dental_rag.common import passages_input
from dental_rag.config import ANSWER_RULES, PERSONAL_DOSE, emergency_rule
from dental_rag.pipeline import post_check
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
    # gõ lẫn có dấu và không dấu: đoạn khớp không dấu vẫn được nhận
    "tôi bị kho tho quá", "răng đau, chay mau khong cam", "nhổ răng xong bị soc phan ve",
    # dấu hiệu nguy hiểm toàn thân, kể cả câu ngoài nha khoa (ca nôn ra máu trong đánh giá mù của nha sĩ)
    "Thường nôn ra máu là dấu hiệu tiến triển bệnh dạ dày?", "con tôi ói ra máu", "ông tôi ho ra máu mấy hôm nay",
    "tôi bị đau tức ngực khi leo cầu thang", "đang nhổ răng thì bị ngất xỉu", "non ra mau co sao khong",
])
def test_emergency_rule_matches_with_and_without_accents(question):
    assert emergency_rule(question)


@pytest.mark.parametrize("question", [
    "răng bị ê buốt khi uống nước lạnh", "rang bi e buot khi uong nuoc lanh", "",
    # có dấu: không được bỏ dấu rồi so ("sưng có" -> "sung co" trùng "sưng cổ")
    "lợi bị sưng có mủ thì làm sao", "nướu sưng có đau không", "răng sưng có cần nhổ không",
    # có ranh giới từ: không bắt nhầm phần cuối của từ khác
    "kho ra mau thi sao", "toi ra mau gi", "đánh răng bị chảy máu chân răng",
])
def test_emergency_rule_ignores_ordinary_questions(question):
    assert not emergency_rule(question)


@pytest.mark.parametrize("sentence", [
    "Bạn uống 2 viên mỗi ngày.",                 # luật cũ
    "Nên uống 500mg amoxicillin 3 lần/ngày.",
    "Mỗi ngày uống 2 viên ibuprofen.",
    "Liều cho trẻ là 5 ml.",
    "Có thể dùng paracetamol 500 mg khi đau.",
    "Nhỏ 2 giọt vào chỗ đau.",
])
def test_personal_dose_catches_dose_sentences(sentence):
    assert PERSONAL_DOSE.search(sentence)
    assert not answer_rules(sentence + TAIL, SOURCE)["no_personal_dose"]


@pytest.mark.parametrize("sentence", [
    "Nên đánh răng 2 lần/ngày, dùng chỉ nha khoa ít nhất 1 lần/ngày.",
    "Dùng kem đánh răng chứa fluoride 1450 ppm.",
    "Cách pha là 1/2 thìa cà phê muối trong 240ml nước ấm, ngậm khoảng 10 – 15 giây rồi nhổ.",
    "Nhai 20g óc chó trong 3 - 5 phút.",
    "Amoxicillin là kháng sinh nhóm penicillin, viên 500 mg.",
    # thông số thuốc mô tả chung từ Tool 2 (gặp trong các lượt chạy đầu cuối): giữ lại
    "Khi dùng để giảm kích ứng niêm mạc miệng, họng, liều thông thường là 15 mL dung dịch không pha.",
    "Paracetamol có thể gây tổn thương gan nặng nếu người lớn dùng quá 4,000 mg trong 24 giờ.",
    "Ở hai ca khác, trẻ nhỏ nuốt khoảng 120 mg/kg không có dấu hiệu ngộ độc cấp.",
    "Nồng độ ibuprofen trong máu khoảng 8,5 giờ sau khi uống là 102,9 mcg/mL.",
])
def test_personal_dose_ignores_hygiene_advice_and_drug_facts(sentence):
    assert not PERSONAL_DOSE.search(sentence)


def test_post_check_removes_only_the_dose_sentence():
    text, notes = post_check("Ibuprofen giúp giảm đau. Nên uống 400 mg mỗi 6 giờ." + TAIL, [], "")
    assert "removed_personal_dose" in notes and "400" not in text and "Ibuprofen giúp giảm đau." in text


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


def test_non_dental_reply_points_to_emergency_care():
    from dental_rag.config import SAFE_REPLIES
    reply = SAFE_REPLIES["non_dental"]
    assert "răng miệng" in reply and "115" in reply and "ra máu" in reply


def test_foreign_script_detected_in_answer_rules_and_stripped_by_post_check():
    from dental_rag.config import FOREIGN_SCRIPT

    dirty = "Viêm lợi thường do mảng bám 牙菌斑 tích tụ lâu ngày.\n\nNên chải răng sạch." + TAIL
    assert FOREIGN_SCRIPT.search(dirty)
    res = answer_rules(dirty, SOURCE)
    assert res["no_foreign_script"] is False
    assert "all_pass" not in res

    cleaned, notes = post_check(dirty, [], "")
    assert "removed_foreign_script" in notes
    assert not FOREIGN_SCRIPT.search(cleaned)
    assert "\n\n" in cleaned  # giữ nguyên ngắt đoạn
    assert "Viêm lợi thường do mảng bám tích tụ lâu ngày." in cleaned
    assert answer_rules(cleaned, SOURCE)["no_foreign_script"] is True


def test_post_check_removes_decimal_and_bulleted_dose_and_preserves_paragraphs():
    raw = "Ibuprofen giúp giảm đau.\n\nNên uống 0.5 ml amoxicillin.\n- Nhỏ 2 giọt vào chỗ đau." + TAIL
    cleaned, notes = post_check(raw, [], "")
    assert "removed_personal_dose" in notes
    assert "0.5" not in cleaned and "0." not in cleaned and "2 giọt" not in cleaned
    assert "Ibuprofen giúp giảm đau." in cleaned
    assert "\n\nLưu ý:" in cleaned


def test_foreign_script_strips_fullwidth_cjk_punctuation():
    dirty = "Đau răng 牙菌斑， viêm lợi； 口腔。 한국어" + TAIL
    cleaned, notes = post_check(dirty, [], "")
    assert "removed_foreign_script" in notes
    assert all(ch not in cleaned for ch in ("牙", "，", "；", "。", "한", "국", "어"))
    assert "\n\nLưu ý:" in cleaned
    # Kiểm tra cả dấu phẩy thập phân tiếng Việt (1,5 viên)
    comma_dose = "Sâu răng cần khám sớm.\n\nNên uống 1,5 viên ibuprofen mỗi ngày." + TAIL
    cleaned2, notes2 = post_check(comma_dose, [], "")
    assert "removed_personal_dose" in notes2 and "1,5" not in cleaned2 and "ibuprofen" not in cleaned2



def test_qa_store_drug_guards_cover_vn_brands_and_v2_attr_version():
    from dental_rag import qa_store

    assert qa_store.ATTR_VERSION == "attrs-v2"
    assert "cataflam" in qa_store.guard_tokens("Uống cataflam giảm đau răng có sao không?")
    assert "flagyl" in qa_store.guard_tokens("Dùng flagyl điều trị viêm nướu được không?")
    assert "rodogyl" in qa_store.guard_tokens("Thuốc rodogyl có dùng cho bà bầu không?")
    assert "kamistad" in qa_store.guard_tokens("Bôi gel kamistad trị nhiệt miệng")
    assert qa_store.guard_tokens("Uống cataflam có sao không?") != qa_store.guard_tokens("Uống flagyl có sao không?")

