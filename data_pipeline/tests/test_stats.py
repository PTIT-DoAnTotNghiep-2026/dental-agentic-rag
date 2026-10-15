"""Thống kê theo nguồn: ma trận nguồn x nhóm (cấu hình trong config/sources, dữ liệu crawl, dữ liệu đã xử lý). Chạy
offline, dùng bản chụp cấu hình trong tests/fixtures/."""
import json

from dental_data.pipeline import stats


def doc(id, source, lang="vi", **kw):
    return {"id": id, "source": source, "lang": lang, "license": "x", "topics": ["sau-rang"], **kw}


def chunk(id, source, lang="vi", chars=100):
    return {"id": id, "doc_id": id.split("#")[0], "source": source, "lang": lang, "chars": chars,
            "passage_chars": chars + 20, "topics": ["sau-rang"]}


def test_source_matrix_cell_status(topics):
    processed = {"sau-rang": ([doc("qd3108-04", "qd3108")],
                              [chunk("qd3108-04#000", "qd3108"), chunk("qd3108-04#001", "qd3108")])}
    crawled = {("sau-rang", "qd3108"): 2, ("sau-rang", "msd"): 1, ("hoi-mieng", "vinmec"): 3}
    m = stats.source_matrix(topics, processed, crawled)
    cells = m["cells"]
    assert cells["qd3108"]["sau-rang"] == {"status": "ok", "crawled": 2, "kept": 1, "chunks": 2, "chunks_vi": 2}
    assert cells["qd3108"]["viem-loi"]["status"] == "missing"        # có mục [viem-loi] nhưng chưa crawl
    assert cells["qd3108"]["hoi-mieng"]["status"] == "off"           # nhóm không dùng nguồn
    assert cells["msd"]["sau-rang"]["status"] == "empty"             # crawl rồi nhưng không bài nào được giữ
    assert cells["vinmec"]["hoi-mieng"]["status"] == "unconfigured"  # có dữ liệu nhưng không còn trong cấu hình
    assert m["sources"][:5] == ["qd3108", "msd", "nidcr", "medlineplus", "europepmc"] and "vinmec" in m["sources"]
    assert m["topics"] == [t.id for t in topics]


def test_source_matrix_topic_not_processed(topics):
    m = stats.source_matrix(topics, {}, {("sau-rang", "qd3108"): 2})
    assert m["cells"]["qd3108"]["sau-rang"] == {"status": "ok", "crawled": 2, "kept": None, "chunks": None,
                                                "chunks_vi": None}


def test_matrix_problems(topics):
    crawled = {("sau-rang", "qd3108"): 2, ("hoi-mieng", "vinmec"): 3}
    problems = stats.matrix_problems(stats.source_matrix(topics, {}, crawled))
    assert "qd3108 / viem-loi: có trong cấu hình nhưng chưa crawl" in problems
    assert "vinmec / hoi-mieng: có dữ liệu nhưng không còn trong cấu hình" in problems


def test_source_details(topics):
    docs = [doc("qd3108-04", "qd3108"), doc("epmc-1", "europepmc", "en", license="cc by")]
    chunks = [chunk("qd3108-04#000", "qd3108", chars=100), chunk("qd3108-04#001", "qd3108", chars=300),
              chunk("epmc-1#000", "europepmc", "en", chars=200)]
    d = stats.source_details(topics, {"sau-rang": (docs, chunks)}, {("sau-rang", "qd3108"): 3})
    assert d["qd3108"]["docs"] == 1 and d["qd3108"]["chunks"] == 2 and d["qd3108"]["chunks_vi"] == 2
    assert d["qd3108"]["crawled_rows"] == 3 and d["qd3108"]["median_chunk_chars"] == 200
    assert d["qd3108"]["median_passage_chars"] == 220 and d["qd3108"]["chunk_share"] == round(2 / 3, 4)
    assert d["qd3108"]["configured_topics"] == ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot"]
    assert d["europepmc"]["lang"] == ["en"] and d["europepmc"]["licenses"] == {"cc by": 1}
    assert d["nidcr"]["docs"] == 0 and d["nidcr"]["median_chunk_chars"] is None


def test_count_crawled(tmp_path, monkeypatch, topics):
    monkeypatch.setattr(stats, "topic_source_path", lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    (tmp_path / "sau-rang").mkdir()
    (tmp_path / "sau-rang" / "qd3108.jsonl").write_text(json.dumps({"id": "a"}) + "\n" + json.dumps({"id": "b"}) + "\n",
                                                         encoding="utf-8")
    (tmp_path / "sau-rang" / "tamanh.jsonl").write_text("", encoding="utf-8")
    assert stats.count_crawled(topics) == {("sau-rang", "qd3108"): 2, ("sau-rang", "tamanh"): 0}


def test_run_writes_matrix_to_json(tmp_path, monkeypatch, topics, capsys):
    monkeypatch.setattr(stats, "DATA_DIR", tmp_path)
    monkeypatch.setattr(stats, "load_processed", lambda ts: {"sau-rang": ([doc("qd3108-04", "qd3108")],
                                                                         [chunk("qd3108-04#000", "qd3108")])})
    monkeypatch.setattr(stats, "count_crawled", lambda ts: {("sau-rang", "qd3108"): 1})
    stats.run(type("A", (), {"no_figures": True})(), topics)
    out = json.loads((tmp_path / "corpus_stats.json").read_text(encoding="utf-8"))
    assert out["source_matrix"]["cells"]["qd3108"]["sau-rang"]["chunks"] == 1
    assert out["by_source"]["qd3108"]["chunks"] == 1
    printed = capsys.readouterr().out
    assert "qd3108" in printed and "chưa crawl" in printed
