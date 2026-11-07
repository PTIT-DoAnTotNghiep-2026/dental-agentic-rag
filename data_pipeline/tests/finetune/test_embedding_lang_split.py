"""Triplet tách ngôn ngữ: ghép query_vi / query_en theo ngôn ngữ positive, lọc nhãn an toàn và phạm vi, gộp câu trùng,
tách theo bài, đào negative chỉ trong cùng ngôn ngữ. Chạy offline, Ollama được thay bằng embedder giả."""
from types import SimpleNamespace

import numpy as np

from dental_data.finetune import embedding_lang_split as routed, negatives, queries
from dental_data.storage import read_jsonl, write_jsonl

G = "e-buot"


def doc_in(split: str, prefix: str) -> str:
    """Tên bài đầu tiên (prefix-0, prefix-1, ...) rơi vào phía `split`."""
    i = 0
    while routed.split_of(f"{prefix}-{i}") != split:
        i += 1
    return f"{prefix}-{i}"


def chunk(doc, n, lang):
    return {"id": f"{doc}#{n:03d}", "doc_id": doc, "lang": lang, "embed_text": f"văn bản {doc} {n}", "hash": "h"}


def setup(tmp_path):
    vi_train, en_train, vi_test = doc_in("train", "vi"), doc_in("train", "en"), doc_in("test", "vt")
    chunks = [chunk(vi_train, 0, "vi"), chunk(vi_train, 1, "vi"), chunk(en_train, 0, "en"), chunk(vi_test, 0, "vi")]
    chunks += [chunk(f"{doc_in('train', f'neg{lang}{i}')}", 0, lang) for lang in ("vi", "en") for i in range(3)]
    write_jsonl(tmp_path / "chunks" / G / "chunks.jsonl", chunks)
    ids = [c["id"] for c in chunks]
    q = lambda qid, pos: {"qid": qid, "query": f"gốc {qid}", "pos_ids": pos, "method": "llm", "style": "patient"}
    write_jsonl(tmp_path / "src" / G / "queries_llm.jsonl", [
        q("e-buot-l1", [ids[0]]),               # vi -> query_vi
        q("e-buot-l2", [ids[2]]),               # en -> query_en
        q("e-buot-l3", [ids[0]]),               # gần trùng l1 (cùng positive)
        q("e-buot-l4", [ids[1]]),               # giống hệt l1 nhưng positive khác -> gộp pos_ids
        q("e-buot-l5", [ids[0]]),               # safety khác none -> bỏ
        q("e-buot-l6", [ids[2]]),               # non_dental -> bỏ
        q("e-buot-l7", [ids[3]]),               # bài test
        q("e-buot-l8", [ids[3]]),               # dental_out_of_kb ở bài test -> bỏ
    ])
    write_jsonl(tmp_path / "src" / G / "queries_heading.jsonl", [])
    t = lambda qid, vi, en, safety="none", scope="in_kb": {"qid": qid, "safety": safety, "scope": scope,
                                                             "query_vi": vi, "query_en": en}
    write_jsonl(tmp_path / "req" / "a.teacher.jsonl", [
        t("e-buot-l1", "ê buốt khi uống lạnh", "cold sensitivity"),
        t("e-buot-l2", "ê buốt ngà răng", "dentin hypersensitivity treatment"),
        t("e-buot-l3", "ê buốt khi uống lạnh,", "x"),
        t("e-buot-l4", "Ê buốt khi uống lạnh", "y"),
        t("e-buot-l5", None, None, safety="diagnosis_request", scope=None),
        t("e-buot-l6", None, None, scope="non_dental"),
        t("e-buot-l7", "kem chống ê buốt", "desensitizing toothpaste"),
        t("e-buot-l8", "tẩy trắng răng", "tooth whitening", scope="dental_out_of_kb"),
    ])
    return chunks


def test_build_pairs_by_language_dedupes_and_splits(tmp_path):
    chunks = setup(tmp_path)
    teacher = routed.load_teacher(tmp_path / "req")
    rep = routed.build_group(G, tmp_path / "src", tmp_path / "chunks", teacher, tmp_path / "out")
    train = read_jsonl(tmp_path / "out" / G / "queries_train.jsonl")
    test = read_jsonl(tmp_path / "out" / G / "queries_test.jsonl")

    assert rep["safety"] == 1 and rep["scope_dropped"] == 1
    assert rep["exact_dup_merged"] == 2 and rep["out_of_kb_dropped"] == 1
    by_qid = {r["qid"]: r for r in train}
    assert by_qid["e-buot-l1"]["query"] == "ê buốt khi uống lạnh" and by_qid["e-buot-l1"]["lang"] == "vi"
    assert by_qid["e-buot-l1"]["pos_ids"] == [chunks[0]["id"], chunks[1]["id"]]
    assert sorted(by_qid["e-buot-l1"]["merged_qids"]) == ["e-buot-l3", "e-buot-l4"]
    assert by_qid["e-buot-l2"]["query"] == "dentin hypersensitivity treatment" and by_qid["e-buot-l2"]["lang"] == "en"
    assert [r["qid"] for r in test] == ["e-buot-l7"]


def test_dedupe_drops_near_duplicates_only_with_same_positives():
    rows = [{"qid": "a", "query": "nitrate gel 5% 10% dentin hypersensitivity", "lang": "en", "pos_ids": ["x"]},
            {"qid": "b", "query": "potassium nitrate gel 5% 10% dentin hypersensitivity", "lang": "en", "pos_ids": ["x"]},
            {"qid": "c", "query": "potassium nitrate gel 5% 10% dentin hypersensitivity", "lang": "en", "pos_ids": ["y"]},
            {"qid": "d", "query": "laser dentin hypersensitivity", "lang": "en", "pos_ids": ["x"]}]
    out, exact, near = routed.dedupe(rows)
    # c giống hệt b nên gộp vào b (positive x, y); b khác tập positive với a nên không bị coi là gần trùng a
    assert [r["qid"] for r in out] == ["a", "b", "d"] and exact == 1 and near == 0
    assert out[1]["pos_ids"] == ["x", "y"]
    out, _, near = routed.dedupe(rows[:2] + rows[3:])
    assert [r["qid"] for r in out] == ["a", "d"] and near == 1


class FakeEmbedder:
    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        self.calls += len(texts)
        return negatives.normalize([np.abs(np.random.default_rng(queries._hash(t)).normal(size=8)) for t in texts])


def test_mine_keeps_negatives_in_same_language(tmp_path):
    chunks = setup(tmp_path)
    routed.build_group(G, tmp_path / "src", tmp_path / "chunks", routed.load_teacher(tmp_path / "req"),
                       tmp_path / "out")
    args = SimpleNamespace(model="fake", batch=4, top_k=50, num_neg=15, margin=10.0)
    emb = FakeEmbedder()
    rep = routed.mine_group(G, tmp_path / "chunks", tmp_path / "out", negatives.VectorStore(tmp_path / "emb", "chunks"),
                            negatives.VectorStore(tmp_path / "out" / "emb", "queries"), emb, args)
    lang = {c["id"]: c["lang"] for c in chunks}
    doc = {c["id"]: c["doc_id"] for c in chunks}
    triplets = read_jsonl(tmp_path / "out" / G / "triplets_train.jsonl")
    assert rep["train"] == len(triplets) == 2
    for t in triplets:
        assert t["neg_ids"] and all(lang[n] == t["lang"] for n in t["neg_ids"])
        assert not {doc[n] for n in t["neg_ids"]} & {doc[p] for p in t["pos_ids"]}
    assert rep["base_model"]["test"]["all"]["n"] == 1

    calls = emb.calls  # chạy lại: không mã hóa lại gì
    routed.mine_group(G, tmp_path / "chunks", tmp_path / "out", negatives.VectorStore(tmp_path / "emb", "chunks"),
                      negatives.VectorStore(tmp_path / "out" / "emb", "queries"), emb, args)
    assert emb.calls == calls
