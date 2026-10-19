"""Sinh câu hỏi fine-tune theo nhóm bệnh: đọc câu trả lời LLM, đường dẫn cấu hình được, chọn chunk cân bằng vi-vi /
vi-en, chia khoảng --from/--to, chạy tiếp / gộp không trùng không mất, dùng lại kết quả cho chunk thuộc nhiều nhóm. Chạy
offline, LLM được thay bằng backend giả."""
import json
import re
from types import SimpleNamespace

import pytest

from dental_data.finetune import llm, queries
from dental_data.storage import read_jsonl, write_jsonl


def chunk(id, lang="vi", chars=300, heading="H"):
    return {"id": id, "doc_id": id.split("#")[0], "hash": f"h-{id}", "lang": lang, "source": "x", "url": "",
            "title": "T", "heading": heading, "text": "nội dung " * 30, "passage": "", "chars": chars}


@pytest.fixture
def paths(tmp_path):
    """Bố cục data/chunk_data/<nhóm>/chunks.jsonl, ở thư mục bất kỳ. sau-rang: 7 chunk vi (gồm "shared#000", thuộc cả
    hai nhóm) và 4 chunk en."""
    sau_rang = [chunk(f"vi-{i}#000") for i in range(6)] + [chunk(f"en-{i}#000", lang="en") for i in range(4)]
    write_jsonl(tmp_path / "data" / "sau-rang" / "chunks.jsonl", sau_rang + [chunk("shared#000")])
    write_jsonl(tmp_path / "data" / "viem-loi" / "chunks.jsonl", [chunk("shared#000"), chunk("vl#000")])
    return queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out"))


class FakeClient:
    """Trả về đúng số câu prompt yêu cầu ("viết đúng N câu hỏi")."""

    def __init__(self, *a, **kw):
        pass

    def complete(self, prompt):
        n = int(re.search(r"viết đúng (\d+) câu", prompt).group(1))
        return "```json\n" + json.dumps({"questions": [f"q{i}?" for i in range(n)]}) + "\n```"


def args(**kw):
    base = dict(group="sau-rang", backend="ollama", model="fake", base_url=None, temperature=0.7, generator=None,
                runner="may-a", workers=1, limit=None, start=None, end=None, target=20, parts=None)
    return SimpleNamespace(**base | kw)


@pytest.mark.parametrize("text, expected", [
    ('{"questions": ["a", "b", "c"]}', ["a", "b", "c"]),
    ('Đây là kết quả: ["a", "b", "c"] xong', ["a", "b", "c"]),
    ('<think>{"questions": ["x"]}</think>{"questions": []}', []),
])
def test_parse_questions(text, expected):
    assert llm.parse_questions(text, 3) == expected


@pytest.mark.parametrize("text", ['{"questions": ["a", "b"]}', "không có json"])
def test_parse_questions_rejects_bad_output(text):
    with pytest.raises(llm.LLMError):
        llm.parse_questions(text, 3)


def test_paths_from_env_and_args(tmp_path, monkeypatch):
    monkeypatch.setenv("FINETUNE_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("FINETUNE_OUT_DIR", str(tmp_path / "o"))
    p = queries.Paths.resolve()
    assert p.chunks_file("e-buot") == tmp_path / "d" / "e-buot" / "chunks.jsonl"
    write_jsonl(tmp_path / "d" / "e-buot" / "processed" / "chunks.jsonl", [])  # bố cục đầu ra của process
    assert p.chunks_file("e-buot") == tmp_path / "d" / "e-buot" / "processed" / "chunks.jsonl"
    assert p.answers == tmp_path / "o" / "answers" and p.group_dir("e-buot") == tmp_path / "o" / "e-buot"
    one = queries.Paths.resolve(chunks=str(tmp_path / "x.jsonl"))
    assert one.chunks_file("e-buot") == tmp_path / "x.jsonl"


def test_missing_chunks_explains_how_to_set_path(tmp_path):
    with pytest.raises(SystemExit, match="--data-dir"):
        queries.load_chunks(queries.Paths.resolve(str(tmp_path / "nope")), "sau-rang")


def test_allocate_spreads_questions_when_chunks_are_short():
    pool = [chunk(f"c{i}#000") for i in range(10)]
    assert [k for _, k in queries.allocate(pool, 12)] == [3] * 4          # đủ chunk: 3 câu, chỉ lấy 4 chunk
    assert [k for _, k in queries.allocate(pool, 34)] == [4] * 4 + [3] * 6  # thiếu chunk: dùng hết, thêm câu
    assert [k for _, k in queries.allocate(pool, 99)] == [5] * 10          # tối đa MAX_Q câu mỗi chunk


def test_plan_is_stable_and_balanced(paths):
    chunks = queries.load_chunks(paths, "sau-rang")
    plan = queries.plan_group(chunks, 20)  # cần 21 câu mỗi phía: 7 chunk vi x 3, 4 chunk en x 5
    again = queries.plan_group(list(reversed(chunks)), 20)
    assert [(c["id"], k) for _, c, k in plan.items] == [(c["id"], k) for _, c, k in again.items]
    assert plan.questions("vi") == 21 and plan.questions("en") == 20
    qv = qe = 0
    for _, c, k in plan.items:  # xen kẽ theo số câu tích lũy: hai phía không bao giờ lệch quá MAX_Q
        qv, qe = (qv + k, qe) if c["lang"] == "vi" else (qv, qe + k)
        assert abs(qv - qe) <= queries.MAX_Q
    queries.select(paths, "sau-rang", args(parts=2))
    rows = read_jsonl(paths.group_dir("sau-rang") / "selection.jsonl")
    assert [r["idx"] for r in rows] == list(range(1, 12)) and {r["n_questions"] for r in rows} == {3, 5}


def test_plan_counts_heading_questions_toward_vietnamese_target():
    chunks = ([chunk(f"vi-{i}#000", heading=f"Câu {i}?") for i in range(6)]
              + [chunk(f"en-{i}#000", lang="en") for i in range(20)])
    plan = queries.plan_group(chunks, 20)  # 21 câu mỗi phía; 6 câu heading -> LLM vi chỉ cần 15
    assert plan.heading == 6 and plan.questions("vi") == 15 and plan.questions("en") == 21


def test_heading_queries_are_vietnamese_only(tmp_path):
    rows = [chunk("vi-a#000", heading="Vì sao răng ê buốt?"), chunk("vi-a#001", heading="Vì sao răng ê buốt?"),
            chunk("en-a#000", lang="en", heading="What causes cavities?"), chunk("vi-b#000")]
    write_jsonl(tmp_path / "data" / "e-buot" / "chunks.jsonl", rows)
    out = queries.heading_queries(queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out")), "e-buot")
    assert [(q["query"], q["pos_ids"], q["lang_pair"]) for q in out] == [
        ("Vì sao răng ê buốt?", ["vi-a#000", "vi-a#001"], "vi-vi")]


def test_ranges_split_work_without_overlap(paths, monkeypatch):
    monkeypatch.setattr(queries, "Client", FakeClient)
    queries.run_generate(paths, args(runner="a", start=1, end=4, limit=2))   # ngày 1: một ít
    queries.run_generate(paths, args(runner="a", start=1, end=4))            # ngày 2: phần còn lại của khoảng
    queries.run_generate(paths, args(runner="b", start=5, end=11))           # máy khác, khoảng khác
    rows = queries.load_answers(paths)
    assert len(rows) == 11 and len({r["chunk_id"] for r in rows}) == 11
    assert sum(len(r["questions"]) for r in rows) == 41  # 21 vi + 20 en
    assert sorted(r["idx"] for r in rows if r["runner"] == "a") == [1, 2, 3, 4]
    assert {r["group"] for r in rows} == {"sau-rang"}


def test_chunk_shared_by_groups_is_generated_once(paths, monkeypatch):
    monkeypatch.setattr(queries, "Client", FakeClient)
    queries.run_generate(paths, args(group="sau-rang"))
    queries.run_generate(paths, args(group="viem-loi"))  # chỉ còn "vl#000"
    assert len(queries.load_answers(paths)) == 12  # 11 chunk sau-rang (gồm shared#000) + vl#000
    out = queries.merge(paths, "viem-loi", 20)
    assert sorted({q["pos_id"] for q in out}) == ["shared#000", "vl#000"]
    assert {q["group"] for q in out} == {"viem-loi"}


def test_merge_keeps_earliest_copy_across_runners(paths):
    paths.answers.mkdir(parents=True)
    base = {"chunk_hash": "h-vi-0#000", "group": "sau-rang", "backend": "manual", "prompt_version": "p", "idx": 1,
            "corpus_version": None}
    for name, created, qs in (("a__m1.jsonl", "2026-01-02", ["1", "2", "3"]),
                              ("b__m2.jsonl", "2026-01-01", ["x", "y", "z"])):
        (paths.answers / name).write_text(json.dumps(
            base | {"chunk_id": "vi-0#000", "questions": qs, "generator": name, "runner": name,
                    "created_at": created}) + "\n", encoding="utf-8")
    out = queries.merge(paths, "sau-rang", 20)
    assert [q["query"] for q in out] == ["x", "y", "z"]
    assert out[0]["style"] == "patient" and out[2]["style"] == "keyword"


def test_manual_export_import(paths, tmp_path):
    queries.manual_export(paths, args(start=1, end=6, limit=3))
    queries.manual_export(paths, args(start=1, end=6, limit=3))  # không xuất lại chunk đang chờ trả lời
    pending = [r for f in sorted(paths.manual.glob("pending_sau-rang_*.jsonl")) for r in read_jsonl(f)]
    assert [r["idx"] for r in pending] == [1, 2, 3, 4, 5, 6]

    ans = tmp_path / "ans.json"
    first = pending[0]
    ans.write_text(json.dumps({first["id"]: [f"q{i}" for i in range(first["n_questions"])], pending[1]["id"]: []}),
                   encoding="utf-8")
    imp = SimpleNamespace(file=str(ans), group="sau-rang", generator="claude-opus-5-5", runner="may-a", target=20)
    queries.manual_import(paths, imp)
    queries.manual_import(paths, imp)  # nhập lại không tạo bản trùng
    assert len(queries.load_answers(paths)) == 2
