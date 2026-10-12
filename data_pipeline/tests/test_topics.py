import unicodedata
from types import SimpleNamespace

import pytest

from dental_data.pipeline import process
from dental_data.settings import SOURCES_CONFIG_DIR
from dental_data.sources import REGISTRY
from dental_data.sources.base import section_problems
from dental_data.topics import TopicConfigError, count_hits, load_filters, load_topics, match_topics, select_topics

# ---------- cấu hình thật: config/sources/*.toml (mỗi nguồn một bộ test), config/topics/*.toml (mỗi nhóm một bộ) ----------

REAL = load_topics()
REAL_IDS = [t.id for t in REAL]
SOURCE_FILES = sorted(p.stem for p in SOURCES_CONFIG_DIR.glob("*.toml"))
EXAMPLES = [pytest.param(t, text, should, id=f"{t.id}:{'match' if should else 'no_match'}:{text[:30]}")
            for t in REAL for key, should in (("match", True), ("no_match", False))
            for text in t.examples.get(key, [])]


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_real_source_config_is_valid(name):
    """config/sources/<nguồn>.toml: có crawler tương ứng; mỗi mục [<nhóm>] có danh sách CONFIG_KEY không rỗng, không có
    khóa lạ, giá trị đúng kiểu."""
    assert name in REGISTRY, (f"config/sources/{name}.toml: không có crawler dental_data/sources/"
                              f"{name.replace('-', '_')}.py (gõ sai tên file?)")
    module = REGISTRY[name]
    for t in REAL:
        if name not in t.sources:
            continue
        assert section_problems(t, module) == []
        assert t.config(name).get(module.CONFIG_KEY), f"config/sources/{name}.toml [{t.id}]: {module.CONFIG_KEY} rỗng"
        if name == "europepmc":
            assert t.config(name).get("filter", "base") in load_filters()["europepmc"]


@pytest.mark.parametrize("t", REAL, ids=REAL_IDS)
def test_real_config_process_params_are_valid(t):
    process.resolve_params(t, SimpleNamespace(**dict.fromkeys(process.DEFAULTS)))


@pytest.mark.parametrize("t", REAL, ids=REAL_IDS)
def test_real_config_has_examples(t):
    assert t.examples.get("match"), f"{t.id}: thêm câu mẫu vào mục [examples] match = [...] trong config/topics/{t.id}.toml"


@pytest.mark.parametrize("t, text, should_match", EXAMPLES)
def test_real_config_examples(t, text, should_match):
    """Câu mẫu trong mục [examples] của từng nhóm: match phải khớp từ khóa của nhóm, no_match không được khớp."""
    assert bool(t.pattern.search(unicodedata.normalize("NFC", text))) == should_match


# ---------- bộ máy (bản chụp cấu hình tests/fixtures/topics/) ----------


def test_count_hits(topics):
    caries = next(t for t in topics if t.id == "sau-rang")
    assert count_hits("Caries risk. Root caries. Tooth decay.", caries) == 3
    assert count_hits("Periodontitis only", caries) == 0


def test_select_topics(topics):
    assert select_topics(topics, None) == topics
    assert [t.id for t in select_topics(topics, "hoi-mieng, sau-rang")] == ["sau-rang", "hoi-mieng"]


def test_select_topics_unknown(topics):
    with pytest.raises(TopicConfigError, match="sau-rangg"):
        select_topics(topics, "sau-rangg")


def test_load_filters():
    base = load_filters()["europepmc"]["base"]
    assert "PUB_TYPE" in base and "LANG:eng" in base


def test_match_decomposed_vietnamese(topics):
    assert "sau-rang" in match_topics(unicodedata.normalize("NFD", "Bệnh sâu răng"), topics)


VALID = """id = "x"
order = 1
name = "X"
name_en = "X"
keywords_vi = ['x']
keywords_en = ['x']
"""
MSD = """[x]
articles = ["a"]
"""


def write(tmp_path, name, content, encoding="utf-8", kind="topics"):
    """Ghi tmp_path/<kind>/<name>.toml; trả về thư mục nhóm (tmp_path/topics)."""
    (tmp_path / kind).mkdir(exist_ok=True)
    (tmp_path / kind / f"{name}.toml").write_text(content, encoding=encoding)
    return tmp_path / "topics"


def test_load_topics_with_source_configs(tmp_path):
    write(tmp_path, "x", VALID)
    topics_dir = write(tmp_path, "a", VALID.replace('id = "x"', 'id = "a"').replace("order = 1", "order = 2"))
    write(tmp_path, "msd", MSD, kind="sources")
    topics = load_topics(topics_dir)
    assert [t.id for t in topics] == ["x", "a"]  # theo order, không theo tên file
    assert topics[0].config("msd") == {"articles": ["a"]} and topics[0].sources == {"msd": {"articles": ["a"]}}
    assert topics[1].sources == {} and topics[1].config("msd") == {}  # nhóm a không có mục [a] trong msd.toml


def test_source_config_top_level_keys_are_defaults(tmp_path):
    topics_dir = write(tmp_path, "x", VALID)
    write(tmp_path, "a", VALID.replace('id = "x"', 'id = "a"'))
    write(tmp_path, "europepmc", """filter = "systematic"
[x]
queries = ["q"]
[a]
queries = ["r"]
filter = "base"
""", kind="sources")
    by_id = {t.id: t for t in load_topics(topics_dir)}
    assert by_id["x"].config("europepmc") == {"filter": "systematic", "queries": ["q"]}
    assert by_id["a"].config("europepmc") == {"filter": "base", "queries": ["r"]}  # mục của nhóm ghi đè


def test_source_config_unknown_topic(tmp_path):
    topics_dir = write(tmp_path, "x", VALID)
    write(tmp_path, "msd", MSD + """[sau-rangg]
articles = ["b"]
""", kind="sources")
    with pytest.raises(TopicConfigError, match=r"msd.toml: không có nhóm \[sau-rangg\]"):
        load_topics(topics_dir)


def test_source_section_in_topic_file_is_rejected(tmp_path):
    """Cấu hình nguồn chỉ nằm ở config/sources/; file nhóm không chứa mục nguồn."""
    topics_dir = write(tmp_path, "x", VALID + MSD.replace("[x]", "[msd]"))
    with pytest.raises(TopicConfigError, match=r"config/sources/<nguồn>.toml, mục \[x\]"):
        load_topics(topics_dir)


def test_load_topics_accepts_bom(tmp_path):
    topics_dir = write(tmp_path, "x", VALID, encoding="utf-8-sig")  # Notepad trên Windows lưu kèm BOM
    write(tmp_path, "msd", MSD, encoding="utf-8-sig", kind="sources")
    assert load_topics(topics_dir)[0].sources == {"msd": {"articles": ["a"]}}


@pytest.mark.parametrize("name, content, msg", [
    ("x", VALID.replace("keywords_vi = ['x']", "keywords_vi = ['(unclosed']"), "regex"),
    ("x", VALID.replace("keywords_vi = ['x']", "keywords_vi = []"), "keywords_vi"),
    ("y", VALID, "trùng tên file"),
    ("x", VALID.replace("order = 1", 'order = "1"'), "order"),
    ("x", "id = ", "không đọc được"),
])
def test_invalid_config(tmp_path, name, content, msg):
    topics_dir = write(tmp_path, name, content)
    with pytest.raises(TopicConfigError, match=msg):
        load_topics(topics_dir)


def test_empty_config_dir(tmp_path):
    with pytest.raises(TopicConfigError, match="không có file"):
        load_topics(tmp_path)


def test_examples_and_process_are_not_sources(tmp_path):
    topics_dir = write(tmp_path, "x", VALID + """
[examples]
match = ["x y"]
no_match = ["z"]
[process]
max_chars = 1000
""")
    t = load_topics(topics_dir)[0]
    assert t.examples == {"match": ["x y"], "no_match": ["z"]} and t.process == {"max_chars": 1000}
    assert t.sources == {}


@pytest.mark.parametrize("block", ['match = "x"', 'khop = ["x"]'])
def test_invalid_examples(tmp_path, block):
    topics_dir = write(tmp_path, "x", f"{VALID}\n[examples]\n{block}\n")
    with pytest.raises(TopicConfigError, match="examples"):
        load_topics(topics_dir)
