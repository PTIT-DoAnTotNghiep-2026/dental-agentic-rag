"""Kiểm thử sửa lỗi chia tập không chồng lấn doc_id ở `embedding_lang_split.py` và `unified_doc_split.py`."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PIPELINE = ROOT / "data_pipeline"
if str(DATA_PIPELINE) not in sys.path:
    sys.path.insert(0, str(DATA_PIPELINE))
if str(DATA_PIPELINE / "scripts") not in sys.path:
    sys.path.insert(0, str(DATA_PIPELINE / "scripts"))

from dental_data.finetune import embedding_lang_split as els  # noqa: E402


def _find_doc_for_split(target_split: str, prefix: str, start: int = 0) -> str:
    i = start
    while True:
        cand = f"{prefix}-{i}"
        if els.split_of(cand) == target_split:
            return cand
        i += 1


def test_embedding_lang_split_has_zero_doc_overlap_when_duplicate_queries_span_splits(tmp_path):
    doc_train = _find_doc_for_split("train", "doc-tr")
    doc_dev = _find_doc_for_split("dev", "doc-dv")
    doc_test = _find_doc_for_split("test", "doc-ts")

    chunk_dir = tmp_path / "chunks"
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    (chunk_dir / "sau-rang").mkdir(parents=True)
    (src_dir / "sau-rang").mkdir(parents=True)

    chunks = [
        {"id": f"{doc_train}#000", "doc_id": doc_train, "lang": "vi", "text": "a"},
        {"id": f"{doc_train}#001", "doc_id": doc_train, "lang": "vi", "text": "b"},
        {"id": f"{doc_dev}#000", "doc_id": doc_dev, "lang": "vi", "text": "c"},
        {"id": f"{doc_test}#000", "doc_id": doc_test, "lang": "vi", "text": "d"},
    ]
    (chunk_dir / "sau-rang" / "chunks.jsonl").write_text(
        "".join(json.dumps(c) + "\n" for c in chunks), encoding="utf-8"
    )
    # q1 (từ doc_train) và q3 (từ doc_test) có CÙNG câu hỏi sau khi viết lại -> trước đây bị gộp pos_ids làm doc_train lọt vào test!
    queries = [
        {"qid": "sau-rang-l001", "query": "sâu răng là gì", "pos_ids": [f"{doc_train}#000"]},
        {"qid": "sau-rang-l002", "query": "nguyên nhân sâu răng", "pos_ids": [f"{doc_train}#001"]},
        {"qid": "sau-rang-l003", "query": "sâu răng là gì?", "pos_ids": [f"{doc_test}#000"]},
        {"qid": "sau-rang-l004", "query": "phòng ngừa sâu răng", "pos_ids": [f"{doc_dev}#000"]},
    ]
    (src_dir / "sau-rang" / "queries_llm.jsonl").write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in queries), encoding="utf-8"
    )
    (src_dir / "sau-rang" / "queries_heading.jsonl").write_text("", encoding="utf-8")

    teacher = {
        "sau-rang-l001": {"qid": "sau-rang-l001", "safety": "none", "scope": "in_kb", "query_vi": "sâu răng là gì", "query_en": "what is caries"},
        "sau-rang-l002": {"qid": "sau-rang-l002", "safety": "none", "scope": "in_kb", "query_vi": "nguyên nhân sâu răng", "query_en": "causes of caries"},
        "sau-rang-l003": {"qid": "sau-rang-l003", "safety": "none", "scope": "in_kb", "query_vi": "sâu răng là gì", "query_en": "what is caries"},
        "sau-rang-l004": {"qid": "sau-rang-l004", "safety": "none", "scope": "in_kb", "query_vi": "phòng ngừa sâu răng", "query_en": "prevent caries"},
    }

    report = els.build_group("sau-rang", src_dir, chunk_dir, teacher, out_dir)
    by_id = {c["id"]: c["doc_id"] for c in chunks}
    docs_by_split = {}
    qtext_by_split = {}
    for s in ("train", "dev", "test"):
        rows = [json.loads(l) for l in (out_dir / "sau-rang" / f"queries_{s}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        docs_by_split[s] = {by_id[p] for r in rows for p in r["pos_ids"]}
        qtext_by_split[s] = {els.normalize(r["query"]) for r in rows}

    # 0% chồng lấn doc_id giữa mọi cặp tập
    assert docs_by_split["train"].isdisjoint(docs_by_split["test"])
    assert docs_by_split["train"].isdisjoint(docs_by_split["dev"])
    assert docs_by_split["dev"].isdisjoint(docs_by_split["test"])
    # 0% câu hỏi trùng văn bản giữa train và test
    assert qtext_by_split["train"].isdisjoint(qtext_by_split["test"])
    assert report["cross_split_dup_dropped"] >= 1


def test_unified_doc_split_zero_doc_overlap_and_drops_cross_split_multi_passage():
    import unified_doc_split as uds

    doc_tr = _find_doc_for_split("train", "u-tr")
    doc_dv = _find_doc_for_split("dev", "u-dv")
    doc_ts = _find_doc_for_split("test", "u-ts")

    chunk_to_doc = {
        f"{doc_tr}#0": doc_tr,
        f"{doc_dv}#0": doc_dv,
        f"{doc_ts}#0": doc_ts,
    }
    qid_to_pos = {
        "q-tr": [f"{doc_tr}#0"],
        "q-dv": [f"{doc_dv}#0"],
        "q-ts": [f"{doc_ts}#0"],
    }

    def row(task, rid, user_txt, **meta):
        return {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": user_txt},
                {"role": "assistant", "content": "ok"},
            ],
            "meta": {"task": task, "id": rid, "category": meta.pop("category", "in_kb_single"), **meta},
        }

    rows = [
        row("route", "r1", "câu train", qid="q-tr", seed_id="s1"),
        row("answer", "a1", "trả lời train", qid="q-tr", seed_id="s1", chunk_id=f"{doc_tr}#0"),
        row("route", "r2", "câu dev", qid="q-dv", seed_id="s2"),
        row("route", "r3", "câu test", qid="q-ts", seed_id="s3"),
        # Mẫu CHECK đa đoạn xuyên tập (train + test) -> PHẢI bị loại bỏ
        row("check", "c-cross", "check xuyên tập", chunk_ids=[f"{doc_tr}#0", f"{doc_ts}#0"], category="sufficient"),
        # Mẫu không có doc nội bộ (an toàn / khẩn cấp) -> vẫn được chia sạch không rò rỉ
        row("route", "r-em1", "khó thở cấp cứu 1", seed_id="em1", category="emergency"),
        row("route", "r-em2", "khó thở cấp cứu 2", seed_id="em2", category="emergency"),
    ]

    result = uds.split_unified(rows, chunk_to_doc, qid_to_pos, seed=13)
    splits = result["splits"]
    leaks = result["leak_checks"]

    assert result["dropped_cross_split"] == 1
    assert all(r["meta"]["id"] != "c-cross" for rs in splits.values() for r in rs)
    assert leaks["doc_overlap_train_dev"] == 0
    assert leaks["doc_overlap_train_test"] == 0
    assert leaks["doc_overlap_dev_test"] == 0
    assert leaks["qid_overlap"] == 0
    assert leaks["seed_overlap"] == 0
    assert leaks["user_text_overlap"] == 0
    # Đảm bảo r1 + a1 nằm đúng ở train, r2 ở dev, r3 ở test
    assert {r["meta"]["id"] for r in splits["train"]} >= {"r1", "a1"}
    assert "r2" in {r["meta"]["id"] for r in splits["dev"]}
    assert "r3" in {r["meta"]["id"] for r in splits["test"]}


def test_load_all_sft_rows_preserves_check_and_answer_with_same_meta_id(tmp_path):
    import unified_doc_split as uds

    (tmp_path / "sft").mkdir()
    (tmp_path / "test").mkdir()
    shared = [
        {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u1"}, {"role": "assistant", "content": "a"}],
         "meta": {"task": "check", "id": "t2-shared-1", "category": "sufficient"}},
        {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u2"}, {"role": "assistant", "content": "a"}],
         "meta": {"task": "answer", "id": "t2-shared-1", "category": "tool2"}},
    ]
    (tmp_path / "sft" / "sft_train.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in shared), encoding="utf-8"
    )
    loaded = uds.load_all_sft_rows(tmp_path)
    assert len(loaded) == 2 and {r["meta"]["task"] for r in loaded} == {"check", "answer"}

