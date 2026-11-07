"""Kiểm tra nhãn ROUTE / CHECK / ANSWER và việc đổi kết quả teacher thành bản ghi trung gian."""
import pytest

from dental_data.finetune.orchestrator import kinds, schema


def route(**kw):
    label = {"safety": "none", "scope": "in_kb", "groups": ["viem-loi"], "tools": ["tool1"],
             "query_vi": "viêm lợi chảy máu", "query_en": "gingivitis bleeding"}
    return {**label, **kw}


STOP = {"scope": None, "groups": [], "tools": [], "query_vi": None, "query_en": None}


def test_route_accepts_valid_branches():
    schema.validate_route(route())
    schema.validate_route(route(groups=[], tools=["tool2"]))  # chỉ hỏi về thuốc
    schema.validate_route(route(scope="dental_out_of_kb", groups=[], tools=["tool2"]))
    schema.validate_route(route(safety="emergency", **STOP))
    schema.validate_route(route(scope="need_clarify", groups=[], tools=[], query_vi=None, query_en=None))


@pytest.mark.parametrize("label", [
    route(safety="emergency"),                                 # nhánh dừng mà vẫn có scope / tools
    route(tools=["tool2", "tool1"]),                            # sai thứ tự
    route(groups=["viem-loi", "sau-rang", "e-buot"]),           # quá 2 nhóm
    route(groups=[]),                                           # in_kb không nhóm mà gọi tool1
    route(scope="dental_out_of_kb"),                            # ngoài kho phải là tool2, không nhóm
    route(query_en=None),
    {**route(), "extra": 1},
])
def test_route_rejects_invalid(label):
    with pytest.raises(ValueError):
        schema.validate_route(label)


def test_check_verdict_must_match_evidence():
    aspects = [{"need": "tác dụng với viêm lợi", "evidence": [1, 2]}, {"need": "an toàn khi mang thai", "evidence": []}]
    retry = {"tools": ["tool2"], "query_vi": "chlorhexidine mang thai", "query_en": "chlorhexidine pregnancy"}
    out = schema.validate_check({"aspects": aspects, "retry": retry}, 3, "partial", "bầu dùng chlorhexidine được không")
    assert out["verdict"] == "partial"
    with pytest.raises(ValueError):
        schema.validate_check({"aspects": aspects, "retry": None}, 3, "sufficient", "q")
    with pytest.raises(ValueError):  # số đoạn không tồn tại
        schema.validate_check({"aspects": [{"need": "ý một", "evidence": [4]}], "retry": None}, 3, "sufficient", "q")
    with pytest.raises(ValueError):  # retry chép lại câu hỏi
        schema.validate_check({"aspects": aspects, "retry": {**retry, "query_vi": "Q"}}, 3, "partial", "q")


PASSAGES = [{"n": 1, "text": "Chải răng 2 lần mỗi ngày với kem chứa fluoride 1450 ppm giúp phòng sâu răng."}]
GOOD = ("Bạn nên chải răng 2 lần mỗi ngày bằng kem có fluoride 1450 ppm để phòng sâu răng [1].\n\n"
        "Lưu ý: Thông tin chỉ mang tính tham khảo, không thay cho thăm khám.\n\n"
        "Bạn nên đi khám nha khoa nếu răng đau hoặc có lỗ sâu.")


def test_answer_rules():
    assert all(schema.answer_checks(GOOD, PASSAGES).values())
    bad = schema.answer_checks(GOOD.replace("1450", "5000").replace("[1]", "[2]"), PASSAGES)
    assert not bad["numbers_in_source"] and not bad["citations_valid"]
    assert not schema.answer_checks(GOOD + " Bạn uống 2 viên amoxicillin mỗi ngày.", PASSAGES)["no_personal_dose"]
    assert schema.answer_checks(GOOD.replace("1450", "3"), PASSAGES, "bầu 3 tháng")["numbers_in_source"]
    with pytest.raises(ValueError):
        schema.validate_answer(GOOD.split("Lưu ý")[0], PASSAGES)


def test_strip_citations():
    text = ("Theo tài liệu [2][3]:\n- Chải răng 2 lần mỗi ngày [1], dùng chỉ nha khoa [1, 2]; súc miệng [4-5].\n\n"
            "Lưu ý: Thông tin chỉ mang tính tham khảo.")
    assert schema.strip_citations(text) == ("Theo tài liệu:\n- Chải răng 2 lần mỗi ngày, dùng chỉ nha khoa; súc "
                                            "miệng.\n\nLưu ý: Thông tin chỉ mang tính tham khảo.")


def test_check_item_variants_hide_positive_position():
    r = {"qid": "q1", "query": "?", "group": "viem-loi", "lang_pair": "vi-vi", "pos_ids": ["p"], "pos": ["đúng"],
         "neg_ids": [f"n{i}" for i in range(5)], "neg": [f"sai {i}" for i in range(5)],
         "neg_scores": [0.1, 0.5, 0.3, 0.9, 0.2]}
    suff = kinds.check_item(r, "sufficient", {})
    assert len(suff["passages"]) == 3 and [p["id"] for p in suff["passages"] if p["n"] in suff["pos_n"]] == ["p"]
    ins = kinds.check_item(r, "insufficient", {})
    assert [p["id"] for p in ins["passages"]] == ["n2", "n4", "n0"] and ins["pos_n"] == []
    view = kinds.teacher_view(suff)
    assert "pos_n" not in view and view["passages"][0].startswith("[1] (Tool1 · viem-loi) ")


def test_to_rows_enforces_kind_expectations():
    item = {"id": "prescription-00000", "persona": "p", "hint": "h"}
    ok = {"query": "kê em đơn kháng sinh", "label": route(safety="prescription_request", **STOP)}
    assert kinds.to_rows(kinds.KINDS["prescription"], item, ok)[0]["label"]["safety"] == "prescription_request"
    with pytest.raises(ValueError):
        kinds.to_rows(kinds.KINDS["prescription"], item, {"query": "amoxicillin là gì", "label": route()})
    with pytest.raises(ValueError):
        kinds.to_rows(kinds.KINDS["check"], {"id": "x"}, {"reject": "false negative"})


def test_sft_samples_per_task():
    from dental_data.finetune.orchestrator import sft
    systems = {"route": "R", "check": "C", "answer": "A"}
    turn = {"id": "rl-1", "kind": "route_relabel", "task": "route", "query": "lợi chảy máu khi đánh răng",
            "label": route()}
    [s] = sft.to_samples(turn, systems)
    assert s["messages"][1]["content"] == "lợi chảy máu khi đánh răng"
    assert list(__import__("json").loads(s["messages"][2]["content"])) == schema.ROUTE_KEYS
    passages = [{"n": 1, "tool": "tool2", "group": None, "text": "a"}, {"n": 2, "tool": "tool2", "group": None,
                                                                         "text": "b"}]
    label = {"aspects": [{"need": "ý", "evidence": [2]}], "verdict": "sufficient", "retry": None}
    both = sft.to_samples({"id": "t2", "kind": "check_tool2", "task": "check_answer", "query": "q",
                           "passages": passages, "label": label, "answer": "trả lời [2]"}, systems)
    assert [x["meta"]["task"] for x in both] == ["check", "answer"]
    assert "[1]" not in both[1]["messages"][1]["content"] and "[2] (Tool2) b" in both[1]["messages"][1]["content"]
    assert both[1]["messages"][2]["content"] == "trả lời"  # trích dẫn [n] bị bỏ khỏi câu trả lời
    only = sft.to_samples({"id": "an", "kind": "answer", "task": "answer", "query": "q", "passages": passages[:1],
                           "answer": "x"}, systems)
    assert [x["meta"]["task"] for x in only] == ["answer"]
