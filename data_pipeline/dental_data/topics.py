"""
Đọc cấu hình:
- config/topics/<id>.toml: mỗi nhóm bệnh một file (từ khóa, mục [process] tùy chọn chứa tham số xử lý riêng của nhóm, mục
  [examples] chứa câu mẫu kiểm tra từ khóa); áp dụng cho mọi nguồn.
- config/sources/<nguồn>.toml: mỗi nguồn một file. Mỗi nhóm dùng nguồn này có một mục
  [<id nhóm>] (danh sách bài / truy vấn, tùy chọn riêng của nhóm); khóa ở cấp gốc (trước mục đầu tiên) là tùy chọn mặc
  định cho mọi nhóm.
- config/filters.toml: bộ lọc Europe PMC dùng chung.

Topic.sources gom lại mục của nhóm trong mọi file nguồn: {tên nguồn: {khóa gốc của file nguồn + mục [<id nhóm>]}}.

Từ khóa là regex Python, khớp không phân biệt hoa thường, có ranh giới từ ở hai đầu. Mọi từ khóa (vi + en) của một nhóm
được gộp thành một regex để gắn nhãn tài liệu và đoạn văn.
"""
import dataclasses
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .settings import FILTERS_FILE, TOPICS_DIR

REQUIRED = ("id", "name", "name_en", "keywords_vi", "keywords_en")
# Các mục [...] được phép trong file cấu hình nhóm
PROCESS_SECTION = "process"
EXAMPLES_SECTION = "examples"
EXAMPLE_KEYS = ("match", "no_match")


class TopicConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Topic:
    id: str
    order: int
    name: str
    name_en: str
    keywords_vi: tuple[str, ...]
    keywords_en: tuple[str, ...]
    pattern: re.Pattern
    sources: dict = field(default_factory=dict, compare=False)  # tên nguồn -> mục [<id nhóm>] trong config/sources/<nguồn>.toml
    process: dict = field(default_factory=dict, compare=False)  # mục [process]: tham số xử lý riêng của nhóm
    # mục [examples]: câu phải khớp (match) / không được khớp (no_match) từ khóa của nhóm, kiểm tra bằng pytest
    examples: dict = field(default_factory=dict, compare=False)

    def config(self, source: str) -> dict:
        """Cấu hình của nhóm trong config/sources/<source>.toml; {} nếu nhóm không dùng nguồn đó."""
        return self.sources.get(source, {})


def _compile(tid: str, keywords: list[str]) -> re.Pattern:
    for kw in keywords:
        try:
            re.compile(kw)
        except re.error as e:
            raise TopicConfigError(f"nhóm {tid}: regex lỗi trong từ khóa {kw!r}: {e}") from e
    return re.compile(r"\b(?:" + "|".join(f"(?:{kw})" for kw in keywords) + r")\b", re.IGNORECASE)


def _read(path: Path) -> dict:
    try:
        # utf-8-sig: Notepad trên Windows lưu kèm BOM, tomllib không đọc được BOM
        return tomllib.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise TopicConfigError(f"không đọc được {path}: {e}") from e


def _parse(path: Path) -> Topic:
    data = _read(path)
    for key in REQUIRED:
        if not data.get(key):
            raise TopicConfigError(f"{path}: thiếu hoặc rỗng trường {key}")
    tid = data["id"]
    if tid != path.stem:
        raise TopicConfigError(f"{path}: id = {tid!r} phải trùng tên file ({path.stem!r})")
    order = data.get("order", 0)
    if not isinstance(order, int) or isinstance(order, bool):
        raise TopicConfigError(f"{path}: order phải là số nguyên, đang là {order!r}")
    examples = data.get(EXAMPLES_SECTION, {})
    if not isinstance(examples, dict) or set(examples) - set(EXAMPLE_KEYS) or not all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in examples.values()):
        raise TopicConfigError(f"{path}: [{EXAMPLES_SECTION}] chỉ có các khóa {', '.join(EXAMPLE_KEYS)}, mỗi khóa là "
                               f"danh sách câu [\"...\"]")
    moved = [k for k, v in data.items() if isinstance(v, dict) and k not in (PROCESS_SECTION, EXAMPLES_SECTION)]
    if moved:
        raise TopicConfigError(f"{path}: mục {', '.join(f'[{k}]' for k in moved)} không thuộc file nhóm; cấu hình nguồn "
                               f"nằm ở config/sources/<nguồn>.toml, mục [{tid}]")
    return Topic(
        id=tid, order=order, name=data["name"], name_en=data["name_en"],
        keywords_vi=tuple(data["keywords_vi"]), keywords_en=tuple(data["keywords_en"]),
        pattern=_compile(tid, data["keywords_vi"] + data["keywords_en"]),
        process=data.get(PROCESS_SECTION, {}),
        examples=examples,
    )


def load_source_configs(directory: Path, topic_ids: list[str]) -> dict[str, dict[str, dict]]:
    """{nhóm: {nguồn: cấu hình}} từ config/sources/<nguồn>.toml. Khóa cấp gốc của file nguồn là mặc định cho mọi nhóm,
    mục [<id nhóm>] ghi đè. Mục mang id nhóm không tồn tại bị báo lỗi (thường do gõ sai)."""
    out = {tid: {} for tid in topic_ids}
    for path in sorted(Path(directory).glob("*.toml")):
        data = _read(path)
        defaults = {k: v for k, v in data.items() if not isinstance(v, dict)}
        unknown = [k for k, v in data.items() if isinstance(v, dict) and k not in out]
        if unknown:
            raise TopicConfigError(f"{path}: không có nhóm {', '.join(f'[{k}]' for k in unknown)} "
                                   f"(có: {', '.join(topic_ids)})")
        for tid, section in data.items():
            if isinstance(section, dict):
                out[tid][path.stem] = {**defaults, **section}
    return out


def load_topics(directory: Path = TOPICS_DIR, sources_dir: Path | None = None) -> list[Topic]:
    """Mọi nhóm trong thư mục cấu hình, sắp theo order rồi id, kèm cấu hình nguồn của từng nhóm. sources_dir mặc định là
    thư mục sources/ cạnh thư mục nhóm (config/topics -> config/sources)."""
    directory = Path(directory)
    files = sorted(directory.glob("*.toml"))
    if not files:
        raise TopicConfigError(f"không có file cấu hình nhóm nào (*.toml) trong {directory}")
    topics = sorted((_parse(f) for f in files), key=lambda t: (t.order, t.id))
    configs = load_source_configs(sources_dir or directory.parent / "sources", [t.id for t in topics])
    return [dataclasses.replace(t, sources=configs[t.id]) for t in topics]


def load_filters(path: Path = FILTERS_FILE) -> dict:
    return _read(path)


def select_topics(topics: list[Topic], ids: str | None) -> list[Topic]:
    """Lọc theo danh sách id ("a,b"; tham số --topic / --topics); giữ thứ tự cấu hình. None/rỗng = tất cả."""
    if not ids:
        return topics
    wanted = [x.strip() for x in ids.split(",") if x.strip()]
    unknown = [x for x in wanted if x not in {t.id for t in topics}]
    if unknown:
        raise TopicConfigError(f"nhóm không tồn tại: {', '.join(unknown)} (có: {', '.join(t.id for t in topics)})")
    return [t for t in topics if t.id in wanted]


def ordered(ids, topics: list[Topic]) -> list[str]:
    """Các id nhóm không trùng, theo thứ tự trong cấu hình (order)."""
    ids = set(ids)
    return [t.id for t in topics if t.id in ids]


def _nfc(text: str | None) -> str:
    # tiếng Việt dạng tổ hợp (NFD: "e" + dấu rời) không khớp được từ khóa viết dạng dựng sẵn
    return unicodedata.normalize("NFC", text or "")


def match_topics(text: str, topics: list[Topic]) -> list[str]:
    text = _nfc(text)
    return [t.id for t in topics if t.pattern.search(text)]


def count_hits(text: str, topic: Topic) -> int:
    return sum(1 for _ in topic.pattern.finditer(_nfc(text)))

