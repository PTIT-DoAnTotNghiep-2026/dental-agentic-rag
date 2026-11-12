"""Mẫu CHECK có đoạn gây nhiễu khó (check_hard)."""
import pytest

from dental_data.finetune.orchestrator import kinds


def triplet(n_neg: int = 15) -> dict:
    return {"qid": "viem-loi-l00001", "group": "viem-loi", "lang_pair": "vi-vi", "query": "viêm lợi có lây không",
            "pos_ids": ["pos#0"], "pos": ["đoạn đúng"],
            "neg_ids": [f"neg#{i}" for i in range(n_neg)], "neg": [f"đoạn sai {i}" for i in range(n_neg)],
            "neg_scores": [1 - i / 100 for i in range(n_neg)]}  # neg#0 điểm cao nhất


def ranks(item: dict) -> list[int]:
    return [int(p["id"].split("#")[1]) for p in item["passages"] if p["id"].startswith("neg")]


def test_hard_variants_take_top_ranked_negatives():
    r = triplet()
    ins = kinds.check_item(r, "insufficient_hard", {})
    assert len(ins["passages"]) == 3 and not ins["pos_n"]
    assert all(k < kinds.HARD_TOP for k in ranks(ins))
    suff = kinds.check_item(r, "sufficient_hard", {})
    assert len(suff["pos_n"]) == 1 and all(k < kinds.HARD_TOP for k in ranks(suff))
    assert ins["id"].startswith("ckh-") and ins["variant"] == "insufficient_hard"


def test_plain_insufficient_still_skips_top_negatives():
    assert all(k >= kinds.INSUFFICIENT_SKIP for k in ranks(kinds.check_item(triplet(), "insufficient", {})))


def test_check_hard_kind_shares_check_prompt():
    kind = kinds.KINDS["check_hard"]
    assert kind.task == "check" and kind.prompt.name == "check.md"


def test_to_rows_validates_hard_variant_as_base_verdict():
    kind = kinds.KINDS["check_hard"]
    item = kinds.check_item(triplet(), "insufficient_hard", {})
    retry = {"tools": ["tool1"], "query_vi": "viêm lợi lây qua đường nào", "query_en": "is gingivitis contagious"}
    row = kinds.to_rows(kind, item, {"aspects": [{"need": "viêm lợi có lây", "evidence": []}], "retry": retry})[0]
    assert row["label"]["verdict"] == "insufficient"
    with pytest.raises(ValueError):  # mẫu "chưa đủ" mà teacher ghi bằng chứng
        kinds.to_rows(kind, item, {"aspects": [{"need": "viêm lợi có lây", "evidence": [1]}], "retry": retry})
