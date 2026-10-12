import dataclasses
from types import SimpleNamespace

import pytest

import zipfile

from dental_data import cli, pack
from dental_data.pipeline import process
from dental_data.sources import REGISTRY


@pytest.fixture(autouse=True)
def fixture_config(topics, monkeypatch):
    """CLI chạy trên bản chụp cấu hình (tests/fixtures/topics/), không phụ thuộc cấu hình thật của các nhóm."""
    monkeypatch.setattr(cli, "load_topics", lambda: list(topics))


def test_parse_crawl_commands():
    p = cli.build_parser()
    a = p.parse_args(["crawl", "msd", "--delay", "1", "--topic", "sau-rang"])
    assert (a.command, a.source, a.delay, a.topic) == ("crawl", "msd", 1.0, "sau-rang")
    a = p.parse_args(["crawl", "europepmc", "--max", "5", "--fulltext", "--query", "X", "--topic", "e-buot"])
    assert (a.max, a.fulltext, a.query) == (5, True, ["X"])
    a = p.parse_args(["process", "--topic", "e-buot", "--min-topic-hits", "3", "--keep-methods"])
    assert (a.topic, a.min_topic_hits, a.keep_methods, a.max_chars) == ("e-buot", 3, True, None)
    assert p.parse_args(["process", "--topic", "all", "--no-keep-methods"]).keep_methods is False


@pytest.mark.parametrize("argv", [["crawl", "msd"], ["process"], ["translate", "--dry-run"]])
def test_topic_is_required_and_translate_is_gone(argv):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(argv)


def test_process_runs_selected_topics(monkeypatch):
    calls = []
    monkeypatch.setattr(process.runner, "process_topic", lambda t, topics, params: calls.append((t.id, len(topics))))
    assert cli.main(["process", "--topic", "hoi-mieng"]) == 0
    assert cli.main(["process", "--topic", "all"]) == 0
    assert [c[0] for c in calls] == ["hoi-mieng", "sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
    assert {c[1] for c in calls} == {5}  # gắn nhãn đa nhóm vẫn dùng mọi nhóm (bản chụp có 5 nhóm)


def test_process_bad_config_is_reported(monkeypatch, capsys):
    topics = cli.load_topics()
    bad = dataclasses.replace(topics[-1], process={"max_char": 1})
    monkeypatch.setattr(cli, "load_topics", lambda: topics[:-1] + [bad])
    assert cli.main(["process", "--topic", "hoi-mieng"]) == 1
    assert "không có tham số max_char" in capsys.readouterr().err


def test_unknown_topic_is_reported(capsys):
    assert cli.main(["crawl", "msd", "--topic", "hoi-mien"]) == 1
    err = capsys.readouterr().err
    assert "hoi-mien" in err and "hoi-mieng" in err  # kèm danh sách id hợp lệ


@pytest.fixture
def fake_runs(monkeypatch):
    """Thay run của mọi nguồn bằng hàm ghi lại (nguồn, nhóm, --max); nguồn msd giả lỗi mạng."""
    calls = []

    def fake(name):
        def run(args, topic):
            calls.append((name, topic.id, getattr(args, "max", None)))
            if name == "msd":
                raise RuntimeError("mạng lỗi")
        return run

    for name, mod in REGISTRY.items():
        monkeypatch.setattr(mod, "run", fake(name))
    return calls


def test_crawl_source_not_enabled_for_topic(fake_runs, capsys):
    assert cli.main(["crawl", "nidcr", "--topic", "hoi-mieng"]) == 1
    assert "chưa dùng nguồn nidcr" in capsys.readouterr().err and fake_runs == []


def test_crawl_source_all_topics_skips_disabled(fake_runs, capsys):
    assert cli.main(["crawl", "nidcr", "--topic", "all"]) == 0
    assert [c[1] for c in fake_runs] == ["sau-rang", "viem-loi", "viem-quanh-rang"]
    out = capsys.readouterr().out
    assert "[skip] e-buot" in out and "[skip] hoi-mieng" in out


def test_crawl_source_enabled_nowhere(fake_runs, monkeypatch, capsys):
    topics = [t for t in cli.load_topics() if "nidcr" not in t.sources]
    monkeypatch.setattr(cli, "load_topics", lambda: topics)
    assert cli.main(["crawl", "nidcr", "--topic", "all"]) == 1
    assert "không nhóm nào dùng nguồn nidcr" in capsys.readouterr().err


def test_query_needs_single_topic(fake_runs, capsys):
    assert cli.main(["crawl", "europepmc", "--topic", "all", "--query", "X"]) == 1
    assert "--query" in capsys.readouterr().err


def test_crawl_all_runs_enabled_sources_and_survives_errors(fake_runs, capsys):
    assert cli.main(["crawl", "all", "--topic", "hoi-mieng", "--max", "7"]) == 1
    assert [c[0] for c in fake_runs] == ["msd", "medlineplus", "europepmc"]  # hoi-mieng không bật qd3108, nidcr
    assert all(c[1] == "hoi-mieng" for c in fake_runs)
    assert dict((c[0], c[2]) for c in fake_runs)["europepmc"] == 7
    assert "hoi-mieng/msd" in capsys.readouterr().out


def test_list_shows_sources_and_unknown_sections(monkeypatch, capsys):
    topics = cli.load_topics()
    odd = SimpleNamespace(id="x", name="X", sources={"msd": {}, "europmc": {}})
    monkeypatch.setattr(cli, "load_topics", lambda: topics + [odd])
    assert cli.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "hoi-mieng" in out and "msd, medlineplus, europepmc" in out
    assert "không có crawler cho config/sources/europmc.toml" in out
    # bảng theo nguồn: mỗi nguồn và các nhóm dùng nguồn đó
    assert "nguồn NIDCR" in out and "sau-rang, viem-loi, viem-quanh-rang\n" in out


def test_broken_source_warning_does_not_stop_cli(monkeypatch, capsys):
    monkeypatch.setattr(cli, "SOURCE_PROBLEMS", ["bỏ qua nguồn abc.py: SyntaxError"])
    assert cli.main(["list"]) == 0
    captured = capsys.readouterr()
    assert "[warn] bỏ qua nguồn abc.py" in captured.err and "hoi-mieng" in captured.out


def test_crawl_all_warns_unknown_sections(fake_runs, monkeypatch, capsys):
    topics = cli.load_topics()
    hoi_mieng = topics[-1]
    odd = SimpleNamespace(id=hoi_mieng.id, name=hoi_mieng.name, sources={**hoi_mieng.sources, "europmc": {}})
    monkeypatch.setattr(cli, "load_topics", lambda: topics[:-1] + [odd])
    cli.main(["crawl", "all", "--topic", "hoi-mieng"])
    assert "không có crawler cho config/sources/europmc.toml" in capsys.readouterr().out


def test_bad_source_section_stops_crawl(fake_runs, monkeypatch, capsys):
    topics = cli.load_topics()
    hoi_mieng = topics[-1]
    bad = dataclasses.replace(hoi_mieng, sources={**hoi_mieng.sources, "msd": {"artcles": ["a"]}})
    monkeypatch.setattr(cli, "load_topics", lambda: topics[:-1] + [bad])
    assert cli.main(["crawl", "msd", "--topic", "hoi-mieng"]) == 1
    assert "không có khóa artcles" in capsys.readouterr().err and fake_runs == []
    assert cli.main(["crawl", "all", "--topic", "hoi-mieng"]) == 1
    assert [c[0] for c in fake_runs] == ["medlineplus", "europepmc"]  # các nguồn khác vẫn chạy
    assert cli.main(["list"]) == 0
    assert "[warn] config/sources/msd.toml [hoi-mieng]: không có khóa artcles" in capsys.readouterr().out


def test_pack_and_unpack(tmp_path, monkeypatch, capsys):
    """Gói chứa dữ liệu một nguồn ở mọi nhóm; giải nén gói của nhiều nguồn không ghi đè nhau."""
    src, dst = tmp_path / "a", tmp_path / "b"
    for tid in ("sau-rang", "hoi-mieng"):
        (src / tid).mkdir(parents=True)
        (src / tid / "msd.jsonl").write_text('{"id": "1"}\n', encoding="utf-8")
        (src / tid / "msd.csv").write_text("id\n1\n", encoding="utf-8")
        (src / tid / "nidcr.jsonl").write_text("{}\n", encoding="utf-8")  # nguồn khác: không đóng gói
    (src / "raw" / "msd").mkdir(parents=True)
    (src / "raw" / "msd" / "a.html").write_text("<html>", encoding="utf-8")
    (dst / "sau-rang").mkdir(parents=True)
    (dst / "sau-rang" / "europepmc.jsonl").write_text("{}\n", encoding="utf-8")  # dữ liệu sẵn có trên máy nhận

    out, n = pack.pack("msd", data_dir=src)
    assert (out, n) == (src / "packs" / "msd.zip", 4)
    assert pack.pack("msd", with_raw=True, data_dir=src)[1] == 5
    names = pack.unpack(out, data_dir=dst)
    assert sorted(names) == ["hoi-mieng/msd.csv", "hoi-mieng/msd.jsonl", "sau-rang/msd.csv", "sau-rang/msd.jsonl"]
    assert (dst / "raw" / "msd" / "a.html").exists() and (dst / "sau-rang" / "europepmc.jsonl").exists()
    assert not (dst / "sau-rang" / "nidcr.jsonl").exists()

    monkeypatch.setattr(pack, "DATA_DIR", tmp_path / "trong")
    assert cli.main(["pack", "msd"]) == 1
    assert "chưa có dữ liệu của nguồn msd" in capsys.readouterr().err
    assert cli.main(["pack", "msdd"]) == 1
    assert "không có nguồn msdd" in capsys.readouterr().err


def test_unpack_rejects_unsafe_paths(tmp_path):
    archive = tmp_path / "x.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("../ngoai.txt", "x")
    with pytest.raises(pack.PackError, match="không hợp lệ"):
        pack.unpack(archive, data_dir=tmp_path / "data")
