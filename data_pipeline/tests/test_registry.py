import sys
from types import SimpleNamespace

import pytest

from dental_data.sources import BUILTIN_ORDER, GROUPS, REGISTRY, discover
from dental_data.sources.base import CrawlError, config_option, section_problems

GOOD = 'NAME = "{name}"\nHELP = "h"\nCONFIG_KEY = "pages"\nGROUP = "vi"\ndef add_arguments(p):\n    pass\ndef run(args, topic):\n    pass\n'


def test_registry_has_builtin_sources_first():
    """Nguồn có sẵn đứng đầu theo BUILTIN_ORDER (thứ tự ưu tiên khi khử trùng lặp); nguồn mới thêm vào sau."""
    assert list(REGISTRY)[:len(BUILTIN_ORDER)] == list(BUILTIN_ORDER)


@pytest.mark.parametrize("name", list(REGISTRY))
def test_every_source_follows_contract(name):
    m = REGISTRY[name]
    assert callable(m.add_arguments) and callable(m.run)
    assert isinstance(m.CONFIG_KEY, str) and m.GROUP in GROUPS
    assert isinstance(getattr(m, "OPTIONS", {}), dict) and m.CONFIG_KEY not in getattr(m, "OPTIONS", {})
    assert callable(getattr(m, "clean_text", str))


def test_source_specific_cleaning_lives_in_source():
    assert REGISTRY["europepmc"].clean_text("Caries is common [1, 2] (Smith et al. 2019).") == "Caries is common."
    assert REGISTRY["msd"].clean_text("- Căn nguyên |\nSâu răng") == "Sâu răng"
    assert REGISTRY["medlineplus"].clean_text("Brush daily.\nNIH: National Institute") == "Brush daily."


def topic(sources):
    return SimpleNamespace(id="x", sources=sources, config=lambda name: sources.get(name, {}))


def test_section_problems_reports_typos_and_types():
    m = REGISTRY["europepmc"]
    assert section_problems(topic({"europepmc": {"queries": ["q"], "year_from": 2000}}), m) == []
    problems = section_problems(topic({"europepmc": {"querys": ["q"], "year_from": "2000", "queries": "q"}}), m)
    assert any("không có khóa querys" in p for p in problems)
    assert any("year_from = '2000' sai kiểu" in p for p in problems)
    assert any("queries phải là danh sách" in p for p in problems)


def test_config_option_default_and_type():
    opts = {"filter": "base", "keep_tables": True, "min_len": 1.0}
    t = topic({"x": {"keep_tables": False, "min_len": 2}})
    assert config_option(t, "x", opts, "filter") == "base"  # nhóm không đặt: mặc định
    assert config_option(t, "x", opts, "keep_tables") is False
    assert config_option(t, "x", opts, "min_len") == 2  # số nguyên cho tùy chọn số thực
    with pytest.raises(CrawlError, match="sai kiểu"):
        config_option(topic({"x": {"keep_tables": "no"}}), "x", opts, "keep_tables")


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    """Gói nguồn giả fakesrc/ trong tmp_path; trả về hàm ghi một module vào gói."""
    root = tmp_path / "fakesrc"
    root.mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "base.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield lambda name, content: (root / f"{name}.py").write_text(content, encoding="utf-8")
    for mod in [m for m in sys.modules if m == "fakesrc" or m.startswith("fakesrc.")]:
        del sys.modules[mod]


def run_discover(tmp_path):
    problems = []
    found = discover("fakesrc", [str(tmp_path / "fakesrc")], problems)
    return found, problems


def test_discover_finds_new_source_and_skips_template(pkg, tmp_path):
    pkg("nguon_moi", GOOD.format(name="nguon-moi"))
    pkg("msd", GOOD.format(name="msd"))
    pkg("_template", GOOD.format(name="template"))
    found, problems = run_discover(tmp_path)
    assert list(found) == ["msd", "nguon-moi"]  # nguồn có sẵn trước, nguồn mới sau theo tên
    assert problems == []


def test_broken_source_is_skipped_with_warning(pkg, tmp_path):
    """Một file nguồn hỏng không được làm sập các nguồn khác (và các lệnh khác)."""
    pkg("msd", GOOD.format(name="msd"))
    pkg("thieu", 'NAME = "thieu"\nHELP = "h"\ndef add_arguments(p):\n    pass\n')
    pkg("cu_phap", "def run(:\n")
    found, problems = run_discover(tmp_path)
    assert list(found) == ["msd"]
    assert any("thieu.py thiếu: CONFIG_KEY, GROUP, run" in p for p in problems)
    assert any("cu_phap.py" in p and "SyntaxError" in p for p in problems)


def test_name_must_match_file_name(pkg, tmp_path):
    """Chép _template.py mà quên đổi NAME: báo ngay ở bản chép đầu tiên, không ghi nhầm vào data/<nhóm>/template.jsonl."""
    pkg("abc", GOOD.format(name="template"))
    pkg("nguon_xyz", GOOD.format(name="nguon-xyz"))
    found, problems = run_discover(tmp_path)
    assert list(found) == ["nguon-xyz"]
    assert any("abc.py" in p and "NAME" in p and "'abc'" in p for p in problems)


def test_group_must_be_known(pkg, tmp_path):
    pkg("nguon_x", GOOD.format(name="nguon-x").replace('GROUP = "vi"', 'GROUP = "tieng-viet"'))
    found, problems = run_discover(tmp_path)
    assert found == {} and any("GROUP" in p for p in problems)
