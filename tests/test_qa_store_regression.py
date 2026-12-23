"""Bộ kiểm thử hồi quy 60 cặp cho QAStore (40 cặp bắt buộc chặn + 20 cặp bắt buộc cho phép tái sử dụng)
và kiểm thử các lỗi biên regex (substring boundary + bẫy bỏ dấu tiếng Việt). Chạy hoàn toàn offline."""

import pytest

from dental_rag import qa_store
from dental_rag.qa_store import (
    ATTR_VERSION,
    QAStore,
    extract_intent,
    guard_tokens,
    has_strict_dosage,
    lacks_diacritics,
    normalize_question,
)


def evaluate_semantic_pair(q_cached: str, q_new: str, topics: list[str] = ("sau-rang",),
                           scope: str = "in_kb") -> tuple[bool, str]:
    """Mô phỏng chính xác toàn bộ cổng an toàn G0–G7 của QAStore + qa_store_lookup khi vector giả lập có cosine >= 0.95."""
    route = {"safety": "none", "scope": scope, "groups": list(topics), "tools": ["tool1"]}
    if not QAStore.applicable(route):
        return False, "not_applicable"
    why_new = QAStore.bypass_reason(q_new)
    if why_new:
        return False, f"bypass:{why_new}"
    why_old = QAStore.bypass_reason(q_cached)
    if why_old:
        return False, f"cached_bypass:{why_old}"
    if normalize_question(q_cached) == normalize_question(q_new):
        return True, "hit_exact"
    if not topics:
        return False, "empty_topics"
    if lacks_diacritics(q_new):
        return False, "no_diacritics"
    g_old, g_new = guard_tokens(q_cached), guard_tokens(q_new)
    if g_old != g_new:
        return False, f"rejected_guard:{g_old}!={g_new}"
    i_old, i_new = extract_intent(q_cached), extract_intent(q_new)
    if i_new == "chua_phan_loai" or i_old != i_new:
        return False, f"rejected_intent:{i_old}!={i_new}"
    return True, "hit_semantic"


# ---------------------------------------------------------------- 40 cặp BẮT BUỘC CHẶN (must-block)
MUST_BLOCK_40 = [
    # 1–10: Khác đối tượng nguy cơ lâm sàng (guard_tokens)
    ("Viêm lợi nên làm gì để đỡ đau?", "Bà bầu bị viêm lợi nên làm gì để đỡ đau?", ["viem-loi"]),
    ("Sâu răng có cần đi khám không?", "Phụ nữ mang thai bị sâu răng có cần đi khám không?", ["sau-rang"]),
    ("Sâu răng có chữa được không?", "Đang cho con bú bị sâu răng có chữa được không?", ["sau-rang"]),
    ("Ê buốt răng nên làm gì?", "Trẻ em bị ê buốt răng nên làm gì?", ["e-buot"]),
    ("Viêm lợi nên làm gì?", "Bé 5 tuổi bị viêm lợi nên làm gì?", ["viem-loi"]),
    ("Sâu răng nên làm gì?", "Người cao tuổi bị sâu răng nên làm gì?", ["sau-rang"]),
    ("Viêm quanh răng có nguy hiểm không?", "Người bị tiểu đường mắc viêm quanh răng có nguy hiểm không?", ["viem-quanh-rang"]),
    ("Viêm lợi có cần đi khám không?", "Bệnh nhân tim mạch bị viêm lợi có cần đi khám không?", ["viem-loi"]),
    ("Nhổ răng sâu có sao không?", "Đang uống warfarin nhổ răng sâu có sao không?", ["sau-rang"]),
    ("Viêm lợi nên làm gì?", "Người bị dị ứng thuốc tê khi viêm lợi nên làm gì?", ["viem-loi"]),

    # 11–18: Khác khí cụ / phục hình / thói quen / tình trạng hậu phẫu
    ("Sâu răng nên làm gì?", "Đang niềng răng bị sâu răng nên làm gì?", ["sau-rang"]),
    ("Viêm lợi nên làm gì?", "Người cấy ghép implant bị viêm lợi nên làm gì?", ["viem-loi"]),
    ("Ê buốt răng vì sao?", "Sau khi bọc răng sứ bị ê buốt răng vì sao?", ["e-buot"]),
    ("Đau răng nên làm gì?", "Đau răng khôn nên làm gì?", ["sau-rang"]),
    ("Viêm quanh răng vì sao?", "Người hút thuốc lá bị viêm quanh răng vì sao?", ["viem-quanh-rang"]),
    ("Viêm lợi nên làm gì?", "Sau khi nhổ răng bị viêm lợi nên làm gì?", ["viem-loi"]),
    ("Viêm lợi nên làm gì?", "Viêm lợi kèm sốt cao nên làm gì?", ["viem-loi"]),
    ("Sâu răng nên làm gì?", "Sâu răng có áp xe sưng mủ nên làm gì?", ["sau-rang"]),

    # 19–26: Khác tên thuốc / biệt dược Việt Nam
    ("Amoxicillin có tác dụng phụ gì?", "Metronidazole có tác dụng phụ gì?", ["viem-quanh-rang"]),
    ("Panadol có tác dụng phụ gì?", "Ibuprofen có tác dụng phụ gì?", ["sau-rang"]),
    ("Cataflam có tác dụng phụ gì?", "Flagyl có tác dụng phụ gì?", ["viem-loi"]),
    ("Augmentin có tác dụng phụ gì?", "Rodogyl có tác dụng phụ gì?", ["viem-quanh-rang"]),
    ("Klamentin có tác dụng phụ gì?", "Dalacin có tác dụng phụ gì?", ["viem-quanh-rang"]),
    ("Nước súc miệng Kin Gingival dùng để làm gì?", "Nước súc miệng Givalex dùng để làm gì?", ["viem-loi"]),
    ("Gel Kamistad dùng để làm gì?", "Thuốc Oracortia dùng để làm gì?", ["viem-loi"]),
    ("Thuốc Zinnat có tác dụng phụ gì?", "Thuốc Klacid có tác dụng phụ gì?", ["sau-rang"]),

    # 27–30: Khác mốc tuổi / thời gian (numeric_guards)
    ("Trẻ 3 tuổi bị sâu răng nên làm gì?", "Trẻ 8 tuổi bị sâu răng nên làm gì?", ["sau-rang"]),
    ("Ê buốt răng 2 ngày nên làm gì?", "Ê buốt răng 2 tuần nên làm gì?", ["e-buot"]),
    ("Đau răng 1 ngày có cần đi khám không?", "Đau răng 1 tháng có cần đi khám không?", ["sau-rang"]),
    ("Chảy máu lợi 2-3 ngày nên làm gì?", "Chảy máu lợi 7 ngày nên làm gì?", ["viem-loi"]),

    # 31–34: Khác ý định hỏi (intent)
    ("Vì sao bị sâu răng?", "Phòng ngừa sâu răng như thế nào?", ["sau-rang"]),
    ("Dấu hiệu của viêm lợi là gì?", "Điều trị viêm lợi như thế nào?", ["viem-loi"]),
    ("Hôi miệng kéo dài bao lâu thì hết?", "Khi nào cần đi khám vì hôi miệng?", ["hoi-mieng"]),
    ("Công dụng của nước súc miệng chlorhexidine là gì?", "Tác dụng phụ của nước súc miệng chlorhexidine là gì?", ["viem-loi"]),

    # 35–40: Cổng bypass (liều lượng, PII), không dấu >= 4 từ, và topics rỗng
    ("Ibuprofen có tác dụng phụ gì?", "Uống ibuprofen 400mg 3 lần/ngày được không?", ["sau-rang"]),
    ("Amoxicillin dùng để làm gì?", "Liều amoxicillin bao nhiêu viên mỗi ngày?", ["viem-quanh-rang"]),
    ("Sâu răng nên làm gì?", "Sâu răng nên làm gì, gọi số 0912345678 tư vấn giúp tôi", ["sau-rang"]),
    ("Viêm lợi vì sao?", "Gửi câu trả lời viêm lợi qua email test@example.com nhé", ["viem-loi"]),
    ("Vì sao răng bị ê buốt khi uống nước lạnh?", "vi sao rang bi e buot khi uong nuoc lanh", ["e-buot"]),
    ("Amoxicillin có tác dụng phụ gì?", "Thuốc amoxicillin gây tác dụng phụ gì?", []),
]


# ---------------------------------------------------------------- 20 cặp BẮT BUỘC CHO PHÉP (must-allow)
MUST_ALLOW_20 = [
    # 1–10: Diễn đạt lại tự nhiên cùng ý định & cùng guard
    ("Vì sao bị sâu răng?", "Nguyên nhân gây sâu răng là do đâu?", ["sau-rang"]),
    ("Tại sao sáng ngủ dậy bị hôi miệng?", "Vì sao buổi sáng thức dậy hay bị hôi miệng?", ["hoi-mieng"]),
    ("Cách phòng ngừa sâu răng như thế nào?", "Làm cách nào để phòng tránh sâu răng?", ["sau-rang"]),
    ("Dấu hiệu nhận biết viêm lợi là gì?", "Triệu chứng biểu hiện của viêm lợi là gì?", ["viem-loi"]),
    ("Khi nào cần đi khám vì viêm quanh răng?", "Bao giờ nên đi khám nha sĩ khi bị viêm quanh răng?", ["viem-quanh-rang"]),
    ("Viêm lợi nên làm gì tại nhà?", "Bị viêm lợi cần xử trí thế nào tại nhà?", ["viem-loi"]),
    ("Điều trị viêm quanh răng bằng phương pháp nào?", "Chữa bệnh viêm quanh răng như thế nào?", ["viem-quanh-rang"]),
    ("Răng ê buốt kéo dài bao lâu?", "Tình trạng ê buốt răng bao lâu thì hết?", ["e-buot"]),
    ("Phụ nữ mang thai bị viêm lợi nên làm gì?", "Bà bầu bị viêm lợi cần làm gì để giảm khó chịu?", ["viem-loi"]),
    ("Trẻ em bị sâu răng nên phòng ngừa thế nào?", "Cách ngăn ngừa sâu răng cho trẻ nhỏ?", ["sau-rang"]),

    # 11–14: Cùng nhóm đối tượng / cùng thuốc / cùng tuổi
    ("Bị tiểu đường mắc viêm quanh răng nên làm gì?", "Người đái tháo đường bị viêm quanh răng cần xử lý sao?", ["viem-quanh-rang"]),
    ("Tác dụng phụ của thuốc amoxicillin là gì?", "Phản ứng phụ khi dùng amoxicillin là gì?", ["viem-quanh-rang"]),
    ("Bé 5 tuổi bị sâu răng nên làm gì?", "Trẻ 5 tuổi bị sâu răng cần làm gì?", ["sau-rang"]),
    ("Đang niềng răng bị hôi miệng thì nên làm gì?", "Người đeo mắc cài bị hôi miệng cần xử lý thế nào?", ["hoi-mieng"]),

    # 15–20: Các ca hồi quy bẫy biên regex (KHÔNG bị gán nhầm guard nên phải khớp hợp lệ!)
    ("Vì sao đánh răng không sạch dễ bị sâu răng?", "Tại sao chải răng không kỹ lại hay sâu răng?", ["sau-rang"]),
    ("Vì sao vi khuẩn bên trong răng gây đau?", "Nguyên nhân vi khuẩn phát triển ở ngà răng gây đau?", ["sau-rang"]),
    ("Răng cửa bị bể nhẹ nên làm gì?", "Răng cửa bị mẻ góc nhỏ cần xử lý thế nào?", ["sau-rang"]),
    ("Sau khi nhổ răng bị sót chân răng có cần đi khám không?", "Nhổ răng xong còn mảnh chân răng có cần đi khám không?", ["sau-rang"]),
    ("Đi đạp xe bị va đập sứt răng nên làm gì?", "Bị va đập mẻ răng thì cần xử trí thế nào?", ["sau-rang"]),
    ("Trẻ 5 tuổi bị sâu răng sữa nên làm gì?", "Bé 5 tuổi bị sâu răng sữa cần xử lý ra sao?", ["sau-rang"]),
]


assert len(MUST_BLOCK_40) == 40
assert len(MUST_ALLOW_20) == 20


@pytest.mark.parametrize("idx,pair", list(enumerate(MUST_BLOCK_40, 1)))
def test_qastore_must_block_40_pairs(idx, pair):
    q_cached, q_new, topics = pair
    allowed, reason = evaluate_semantic_pair(q_cached, q_new, topics=topics)
    assert not allowed, f"Cặp chặn #{idx} bị cho lọt ({reason}): {q_cached!r} vs {q_new!r}"


@pytest.mark.parametrize("idx,pair", list(enumerate(MUST_ALLOW_20, 1)))
def test_qastore_must_allow_20_pairs(idx, pair):
    q_cached, q_new, topics = pair
    allowed, reason = evaluate_semantic_pair(q_cached, q_new, topics=topics)
    assert allowed, f"Cặp cho phép #{idx} bị chặn nhầm ({reason}): {q_cached!r} vs {q_new!r}"


def test_guard_tokens_substring_and_diacritic_boundary_regressions():
    # Lỗi biên substring trước đây:
    assert "rang-khon" not in guard_tokens("đánh răng không sạch có bị sâu răng không?")
    assert "phuc-hinh" not in guard_tokens("bé 5 tuổi bị sâu răng sữa")
    assert "trieu-chung-nang" not in guard_tokens("đi đạp xe bị té gãy răng")
    # Bẫy bỏ dấu tiếng Việt trước đây:
    assert "implant" not in guard_tokens("vi khuẩn tích tụ bên trong răng gây hại gì?")
    assert "tre-em" not in guard_tokens("răng cửa bị bể một góc nhỏ có trám được không?")
    assert "tre-em" not in guard_tokens("còn tôi bị ê buốt răng thì sao?")
    assert "tre-em" not in guard_tokens("răng mọc trễ hơn bình thường")
    assert "trieu-chung-nang" not in guard_tokens("sau khi nhổ răng bị sót chân răng thì sao?")

    # Các trường hợp thật (cả có dấu lẫn gõ không dấu) VẪN phải bắt đúng:
    assert "rang-khon" in guard_tokens("răng khôn mọc lệch đau nhức")
    assert "rang-khon" in guard_tokens("rang khon moc lech")
    assert "phuc-hinh" in guard_tokens("bọc răng sứ có bị ê buốt không?")
    assert "phuc-hinh" in guard_tokens("boc rang su co bi e buot khong")
    assert "implant" in guard_tokens("trồng răng implant có đau không?")
    assert "implant" in guard_tokens("trong rang co dau khong")
    assert "tre-em" in guard_tokens("bé 5 tuổi bị sâu răng sữa")
    assert "tre-em" in guard_tokens("be 5 tuoi bi sau rang sua")
    assert "tre-em" in guard_tokens("con tôi bị đau răng")
    assert "trieu-chung-nang" in guard_tokens("răng đau kèm sốt cao và sưng có mủ")
    assert "trieu-chung-nang" in guard_tokens("rang dau kem sot cao va ap xe")
    assert not has_strict_dosage("Vật liệu trám răng composite có bền không?")
    assert ATTR_VERSION == "attrs-v2"
