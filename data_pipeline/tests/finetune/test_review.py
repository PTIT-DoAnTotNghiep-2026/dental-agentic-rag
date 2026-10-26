"""Đối chiếu câu hỏi với chunk: gom theo pos_ids, xếp theo idx của selection, báo chunk không tìm thấy."""
from dental_data.finetune import review


def q(qid, pos_ids, method="llm"):
    return {"qid": qid, "query": f"{qid}?", "pos_id": pos_ids[0], "pos_ids": pos_ids, "method": method,
            "style": "patient", "lang_pair": "vi-vi"}


def test_build_review_groups_by_positive_and_orders_by_idx():
    chunks = [{"id": i, "lang": "vi", "text": i} for i in ("a", "b", "c")]
    queries = [q("l0", ["b"]), q("l1", ["a"]), q("l2", ["b"]), q("h0", ["a", "c"], "heading"), q("x", ["zz"])]
    selection = [{"idx": 1, "chunk_id": "b"}, {"idx": 2, "chunk_id": "a"}]
    items = review.build_review(chunks, queries, selection)
    assert [(it["pos_ids"], [x["qid"] for x in it["queries"]]) for it in items] == [
        (["b"], ["l0", "l2"]), (["a"], ["l1"]), (["a", "c"], ["h0"]), (["zz"], ["x"])]
    assert items[-1]["chunks"] == [None]
    assert "Không thấy chunk `zz`" in review.to_markdown("g", items)
