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
    assert [k for _, k in queries.allocate(pool, 12)] == [4] * 3          # đủ chunk: 4 câu, chỉ lấy 3 chunk
    assert [k for _, k in queries.allocate(pool, 45)] == [5] * 5 + [4] * 5  # thiếu chunk: dùng hết, thêm câu
    assert [k for _, k in queries.allocate(pool, 99)] == [5] * 10          # tối đa MAX_Q câu mỗi chunk


def test_plan_is_stable_and_balanced(paths):
    chunks = queries.load_chunks(paths, "sau-rang")
    plan = queries.plan_group(chunks, 20)  # vi cần 21 câu: 6 chunk x 4; en cần 23 câu: 4 chunk x 5 (tối đa)
    again = queries.plan_group(list(reversed(chunks)), 20)
    assert [(c["id"], k) for _, c, k in plan.items] == [(c["id"], k) for _, c, k in again.items]
    assert plan.questions("vi") == 24 and plan.questions("en") == 20
    qv = qe = 0
    for _, c, k in plan.items:  # xen kẽ theo số câu tích lũy: hai phía không bao giờ lệch quá MAX_Q
        qv, qe = (qv + k, qe) if c["lang"] == "vi" else (qv, qe + k)
        assert abs(qv - qe) <= queries.MAX_Q
    queries.select(paths, "sau-rang", args(parts=2))
    rows = read_jsonl(paths.group_dir("sau-rang") / "selection.jsonl")
    assert [r["idx"] for r in rows] == list(range(1, 11)) and {r["n_questions"] for r in rows} == {4, 5}


def test_plan_counts_heading_questions_toward_vietnamese_target():
    chunks = ([chunk(f"vi-{i}#000", heading=f"Câu {i}?") for i in range(6)]
              + [chunk(f"en-{i}#000", lang="en") for i in range(20)])
    plan = queries.plan_group(chunks, 20)  # vi 21 câu, 6 câu heading -> LLM vi cần 15 (4 chunk x 4); en 23 (6 x 4)
    assert plan.heading == 6 and plan.questions("vi") == 16 and plan.questions("en") == 24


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
    queries.run_generate(paths, args(runner="b", start=5, end=10))           # máy khác, khoảng khác
    rows = queries.load_answers(paths)
    assert len(rows) == 10 and len({r["chunk_id"] for r in rows}) == 10
    assert sum(len(r["questions"]) for r in rows) == 44  # 24 vi + 20 en
    assert sorted(r["idx"] for r in rows if r["runner"] == "a") == [1, 2, 3, 4]
    assert {r["group"] for r in rows} == {"sau-rang"}


def test_chunk_shared_by_groups_is_generated_once(paths, monkeypatch):
    monkeypatch.setattr(queries, "Client", FakeClient)
    queries.run_generate(paths, args(group="sau-rang", target=40))  # dùng hết chunk, 5 câu mỗi chunk
    queries.run_generate(paths, args(group="viem-loi", target=40))  # chỉ còn "vl#000"
    assert len(queries.load_answers(paths)) == 12  # 11 chunk sau-rang (gồm shared#000) + vl#000
    out = queries.merge(paths, "viem-loi", 40)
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


def legacy_answers(paths, ids, n=3, created="2026-01-01", name="old__m.jsonl"):
    """Bản ghi vòng đầu (không có `offset`, `styles`): n câu mỗi chunk."""
    paths.answers.mkdir(parents=True, exist_ok=True)
    with (paths.answers / name).open("a", encoding="utf-8") as f:
        for cid in ids:
            f.write(json.dumps({"chunk_id": cid, "group": "sau-rang", "idx": None, "chunk_hash": f"h-{cid}",
                                "questions": [f"{cid} cũ {i}?" for i in range(n)], "generator": "m",
                                "backend": "manual", "prompt_version": "old", "corpus_version": None, "runner": "x",
                                "created_at": created}, ensure_ascii=False) + "\n")


def test_next_styles_fill_missing_styles_in_order():
    assert queries.next_styles([], 4) == ["patient", "expert", "keyword", "scenario"]
    assert queries.next_styles(["patient", "expert", "keyword"], 2) == ["scenario", "expert"]
    assert queries.next_styles(["patient", "expert", "keyword", "patient"], 1) == ["scenario"]


def test_low_value_sections_are_left_out_of_plan():
    chunks = ([chunk(f"en-{i}#000", lang="en") for i in range(4)]
              + [chunk("bias#000", lang="en", heading="3. Results > 3.2. Risk of Bias of the Included Studies"),
                 chunk("lim#000", lang="en", heading="Discussion > Limitations"),
                 chunk("vi-0#000")])
    ids = {c["id"] for _, c, _ in queries.plan_group(chunks, 40).items}
    assert ids == {"en-0#000", "en-1#000", "en-2#000", "en-3#000", "vi-0#000"}


def test_generate_extends_chunks_that_already_have_questions(paths, monkeypatch):
    prompts = []

    class Recording(FakeClient):
        def complete(self, prompt):
            prompts.append(prompt)
            return super().complete(prompt)

    monkeypatch.setattr(queries, "Client", Recording)
    plan = queries.plan_group(queries.load_chunks(paths, "sau-rang"), 20)
    legacy_answers(paths, [c["id"] for _, c, _ in plan.items])  # vòng đầu: 3 câu mỗi chunk
    queries.run_generate(paths, args())
    new = [r for r in queries.load_answers(paths) if "offset" in r]
    assert len(new) == len(plan.items) and {r["offset"] for r in new} == {3}
    assert all(r["styles"][0] == "scenario" for r in new)
    assert "- vi-" in prompts[0] or "- en-" in prompts[0]  # prompt kèm câu đã có
    queries.run_generate(paths, args())  # đã đủ câu: không sinh nữa
    assert len(queries.load_answers(paths)) == 2 * len(plan.items)

    out = queries.merge(paths, "sau-rang", 20)
    assert len(out) == plan.questions("vi") + plan.questions("en")
    first = [q for q in out if q["pos_id"] == plan.items[0][1]["id"]]
    assert [q["style"] for q in first][:4] == ["patient", "expert", "keyword", "scenario"]
    assert first[0]["prompt_version"] == "old" and first[3]["prompt_version"] == queries.prompt_version()


def test_empty_extension_closes_chunk_and_earliest_copy_wins(paths):
    legacy_answers(paths, ["vi-0#000"])
    base = {"chunk_id": "vi-0#000", "group": "sau-rang", "idx": None, "chunk_hash": "h-vi-0#000", "offset": 3,
            "generator": "m", "backend": "manual", "prompt_version": "p", "corpus_version": None, "runner": "x"}
    (paths.answers / "a__m.jsonl").write_text(
        json.dumps(base | {"questions": [], "styles": [], "created_at": "2026-02-01"}) + "\n"
        + json.dumps(base | {"questions": ["muộn?"], "styles": ["scenario"], "created_at": "2026-03-01"}) + "\n",
        encoding="utf-8")
    chain = queries.chains(queries.load_answers(paths))["vi-0#000"]
    assert queries.todo_for(chain, 5)[1] == 0  # [] ở offset 3: hết ý, không sinh thêm
    assert [q["query"] for q in queries.merge(paths, "sau-rang", 20)] == [f"vi-0#000 cũ {i}?" for i in range(3)]


def test_manual_export_import_extension(paths, tmp_path):
    plan = queries.plan_group(queries.load_chunks(paths, "sau-rang"), 20)
    _, c, k = plan.items[0]
    legacy_answers(paths, [c["id"]])
    write_jsonl(paths.manual / "pending_sau-rang_old_00001-00001.jsonl", [{"id": c["id"], "n_questions": 3}])
    queries.manual_export(paths, args(start=1, end=1))  # file pending cũ (offset 0) không chặn việc sinh thêm
    queries.manual_export(paths, args(start=1, end=1))  # đang chờ: không xuất lại
    rows = [r for f in sorted(paths.manual.glob("pending_sau-rang_may-a_*.jsonl")) for r in read_jsonl(f)]
    assert len(rows) == 1 and rows[0]["offset"] == 3 and rows[0]["n_questions"] == k - 3
    assert rows[0]["styles"][0] == "scenario" and len(rows[0]["existing"]) == 3

    ans = tmp_path / "ans.json"
    ans.write_text(json.dumps({c["id"]: [f"mới {i}?" for i in range(k - 3)]}), encoding="utf-8")
    imp = SimpleNamespace(file=str(ans), group="sau-rang", generator="claude-opus-5-5", runner="may-a", target=20)
    queries.manual_import(paths, imp)
    queries.manual_import(paths, imp)  # đã đủ câu: không nhập lại
    chain = queries.chains(queries.load_answers(paths))[c["id"]]
    assert len(chain) == 2 and chain[1]["offset"] == 3 and queries.todo_for(chain, k)[1] == 0
