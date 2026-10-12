"""europepmc.run với API giả cho một nhóm: --max đếm bài mới, chạy lại lấy bài kế tiếp, bộ lọc của nhóm, --fresh dựng lại
file của nhóm, toàn văn dùng lại từ cache."""
from argparse import Namespace
from types import SimpleNamespace

import pytest

from dental_data.sources import europepmc
from dental_data.sources.base import CrawlError
from dental_data.storage import read_jsonl

JATS = b"<article><body><sec><title>Intro</title><p>Full text.</p></sec></body></article>"


class FakeAPI:
    """RESULTS: truy vấn -> id các bài trả về theo thứ hạng; bài có id trong OA là Open Access (cc by)."""
    RESULTS: dict = {}
    OA: set = set()
    queries: list = []
    fulltext_calls = 0

    def __init__(self, delay, sort):
        pass

    def search(self, query):
        FakeAPI.queries.append(query)
        q = query[1:query.index(") AND ")] if query.startswith("(") else query
        ids = FakeAPI.RESULTS[q]
        yield {"_hitCount": len(ids)}
        for i in ids:
            oa = i in FakeAPI.OA
            yield {"id": str(i), "source": "MED", "title": f"Paper {i}", "abstractText": "x",
                   "isOpenAccess": "Y" if oa else "N", "pmcid": f"PMC{i}" if oa else "", "license": "cc by" if oa else ""}

    def fulltext(self, pmcid):
        FakeAPI.fulltext_calls += 1
        return JATS


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(europepmc, "EuropePMC", FakeAPI)
    monkeypatch.setattr(europepmc, "topic_source_path", lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    monkeypatch.setattr(europepmc, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr(europepmc, "load_filters", lambda: {"europepmc": {"base": "F_BASE", "systematic": "F_SR"}})
    monkeypatch.setattr(FakeAPI, "RESULTS", {"A": [1, 2, 3, 4, 5], "B": [2, 6]})
    monkeypatch.setattr(FakeAPI, "OA", set())
    monkeypatch.setattr(FakeAPI, "queries", [])
    monkeypatch.setattr(FakeAPI, "fulltext_calls", 0)
    return tmp_path / "t1" / "europepmc.jsonl"


def run(topic, max_n=0, filter="", fresh=False, fulltext=False, query=None):
    args = Namespace(query=query, filter=filter, max=max_n, fulltext=fulltext, licenses=europepmc.DEFAULT_LICENSES,
                     sort="", delay=0, fresh=fresh)
    return europepmc.run(args, topic)


def topic(tid, query, flt):
    cfg = {"queries": [query], "filter": flt}
    return SimpleNamespace(id=tid, config=lambda name: cfg if name == "europepmc" else {})


T1 = topic("t1", "A", "base")
T2 = topic("t2", "B", "systematic")


def ids(path):
    return [r["id"] for r in read_jsonl(path)]


def test_rerun_fetches_next_new_articles(out, capsys):
    run(T1, max_n=2)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-2"]
    run(T1, max_n=2)
    assert ids(out) == [f"epmc-MED-{i}" for i in (1, 2, 3, 4)]
    assert "+2 bài mới (bỏ qua 2 đã có)" in capsys.readouterr().out
    run(T1, max_n=2)
    assert ids(out) == [f"epmc-MED-{i}" for i in (1, 2, 3, 4, 5)]
    assert "hết kết quả" in capsys.readouterr().out
    run(T1, max_n=2)
    assert len(ids(out)) == 5  # không ghi trùng


def test_max_zero_takes_all(out):
    run(T1, max_n=0)
    assert len(ids(out)) == 5


def test_topic_filter_and_override(out):
    run(T2, filter=None)
    assert FakeAPI.queries == ["(B) AND F_SR"]
    assert {r["filter"] for r in read_jsonl(out.parent.parent / "t2" / "europepmc.jsonl")} == {"systematic"}
    run(T1, filter="F_X")
    assert FakeAPI.queries[-1] == "(A) AND F_X"


def test_same_article_in_two_topics_saved_in_both(out):
    run(T1)
    run(T2)
    t2 = out.parent.parent / "t2" / "europepmc.jsonl"
    assert "epmc-MED-2" in ids(out) and "epmc-MED-2" in ids(t2)
    assert {r["id"]: r["topics"] for r in read_jsonl(t2)} == {"epmc-MED-2": ["t2"], "epmc-MED-6": ["t2"]}


def test_custom_query_replaces_topic_queries(out):
    FakeAPI.RESULTS["Z"] = [9]
    run(T1, query=["Z"])
    assert ids(out) == ["epmc-MED-9"]


def test_fresh_rebuilds_topic_file(out):
    run(T1)
    assert len(ids(out)) == 5
    FakeAPI.RESULTS["A"] = [1, 2]  # bộ lọc chặt hơn: truy vấn A chỉ còn 2 bài
    run(T1, fresh=True)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-2"]
    assert not out.with_name(out.name + ".new").exists()


def test_fresh_keeps_old_file_if_interrupted(out, monkeypatch):
    run(T1)
    monkeypatch.setattr(europepmc, "make_doc", lambda **kw: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        run(T1, fresh=True)
    assert len(ids(out)) == 5


def test_fulltext_reused_from_raw_cache(out):
    FakeAPI.OA = {1}
    run(T1, fulltext=True)
    assert FakeAPI.fulltext_calls == 1
    run(T1, fulltext=True, fresh=True)
    assert FakeAPI.fulltext_calls == 1  # lần dựng lại đọc toàn văn từ data/raw, không tải lại
    doc = read_jsonl(out)[0]
    assert doc["has_fulltext"] and doc["sections"][-1]["text"] == "Full text."


def test_unknown_filter_is_reported(out):
    with pytest.raises(CrawlError, match="khong-co"):
        run(topic("t3", "A", "khong-co"), filter=None)
