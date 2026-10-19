"""Sinh câu hỏi fine-tune: đọc câu trả lời LLM, đường dẫn cấu hình được, chia khoảng --from/--to, chạy tiếp / gộp không
trùng không mất. Chạy offline, LLM được thay bằng backend giả."""
import json
from types import SimpleNamespace

import pytest

from dental_data.finetune import llm, queries
from dental_data.storage import read_jsonl, write_jsonl


def chunk(id, lang="vi", group="sau-rang", chars=300):
    return {"id": id, "doc_id": id.split("#")[0], "hash": f"h-{id}", "lang": lang, "source": "x", "url": "",
            "title": "T", "heading": "H", "text": "H\nnội dung " * 30, "passage": "", "chars": chars,
            "disease_groups": [group]}


@pytest.fixture
def paths(tmp_path):
    """Corpus đặt ở một thư mục bất kỳ, kết quả ở thư mục khác: không phụ thuộc data/ của repo."""
    corpus = [chunk(f"vi-{i}#000") for i in range(6)] + [chunk(f"en-{i}#000", lang="en") for i in range(4)]
    write_jsonl(tmp_path / "shared" / "corpus.jsonl", corpus)
    return queries.Paths.resolve(str(tmp_path / "shared" / "corpus.jsonl"), str(tmp_path / "out"))


class FakeClient:
    def __init__(self, *a, **kw):
        pass

    def complete(self, prompt):
        return '```json\n{"questions": ["a?", "b?", "c"]}\n```'


def args(**kw):
    base = dict(backend="ollama", model="fake", base_url=None, temperature=0.7, generator=None, runner="may-a",
                workers=1, limit=None, start=None, end=None, en_per_group=10, parts=None)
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
    monkeypatch.setenv("FINETUNE_CORPUS", str(tmp_path / "x" / "corpus.jsonl"))
    monkeypatch.delenv("FINETUNE_OUT_DIR", raising=False)
    p = queries.Paths.resolve()
    assert p.corpus == tmp_path / "x" / "corpus.jsonl" and p.answers == tmp_path / "x" / "answers"
    assert queries.Paths.resolve(out_dir=str(tmp_path / "o")).answers == tmp_path / "o" / "answers"


def test_missing_corpus_explains_how_to_set_path(tmp_path):
    with pytest.raises(SystemExit, match="--corpus"):
        queries.load_corpus(queries.Paths.resolve(str(tmp_path / "nope.jsonl")))


def test_selection_is_stable_and_vietnamese_first(paths):
    corpus = queries.load_corpus(paths)
    a = queries.select_chunks(corpus, 2)
    b = queries.select_chunks(list(reversed(corpus)), 2)
    assert [c["id"] for c in a] == [c["id"] for c in b]
    assert [c["lang"] for c in a] == ["vi"] * 6 + ["en"] * 2
    queries.select(paths, args(parts=2))
    assert [r["idx"] for r in read_jsonl(paths.selection)] == list(range(1, 11))


def test_ranges_split_work_without_overlap(paths, monkeypatch):
    monkeypatch.setattr(queries, "Client", FakeClient)
    queries.run_generate(paths, args(runner="a", start=1, end=4, limit=2))   # ngày 1: một ít
    queries.run_generate(paths, args(runner="a", start=1, end=4))            # ngày 2: phần còn lại của khoảng
    queries.run_generate(paths, args(runner="b", start=5, end=10))           # máy khác, khoảng khác
    rows = queries.load_answers(paths)
    assert len(rows) == 10 and len({r["chunk_id"] for r in rows}) == 10
    assert sorted(r["idx"] for r in rows if r["runner"] == "a") == [1, 2, 3, 4]
    assert {r["corpus_version"] for r in rows} == {queries.corpus_version(queries.load_corpus(paths))}


def test_merge_keeps_earliest_copy_across_runners(paths):
    paths.answers.mkdir(parents=True)
    base = {"chunk_hash": "h-vi-0#000", "backend": "manual", "prompt_version": "p", "idx": 1, "corpus_version": None}
    for name, created, qs in (("a__m1.jsonl", "2026-01-02", ["1", "2", "3"]),
                              ("b__m2.jsonl", "2026-01-01", ["x", "y", "z"])):
        (paths.answers / name).write_text(json.dumps(
            base | {"chunk_id": "vi-0#000", "questions": qs, "generator": name, "runner": name,
                    "created_at": created}) + "\n", encoding="utf-8")
    queries.merge(paths)
    out = read_jsonl(paths.llm_queries)
    assert [q["query"] for q in out] == ["x", "y", "z"]
    assert out[0]["style"] == "patient" and out[2]["style"] == "keyword"


def test_manual_export_import(paths, tmp_path):
    queries.manual_export(paths, args(start=1, end=6, limit=3))
    queries.manual_export(paths, args(start=1, end=6, limit=3))  # không xuất lại chunk đang chờ trả lời
    pending = [r for f in sorted(paths.manual.glob("pending_*.jsonl")) for r in read_jsonl(f)]
    assert [r["idx"] for r in pending] == [1, 2, 3, 4, 5, 6]

    ans = tmp_path / "ans.json"
    ans.write_text(json.dumps({pending[0]["id"]: ["a", "b", "c"], pending[1]["id"]: []}), encoding="utf-8")
    imp = SimpleNamespace(file=str(ans), generator="claude-opus-5-5", runner="may-a")
    queries.manual_import(paths, imp)
    queries.manual_import(paths, imp)  # nhập lại không tạo bản trùng
    assert len(queries.load_answers(paths)) == 2
