"""Phần dùng chung của các crawler: tải trang web lịch sự có cache, ghi tài liệu của một nguồn."""
from pathlib import Path

from ..http import load_robots, make_session, polite_get
from ..settings import topic_source_path
from ..storage import export_sections_csv, write_jsonl


class CrawlError(RuntimeError):
    """Lỗi làm cả nguồn phải dừng (không đọc được robots.txt, trang mục đổi cấu trúc...)."""


class WebFetcher:
    """Tải trang HTML: đọc robots.txt ở lần tải đầu tiên, nghỉ `delay` giây giữa các request, cache vào thư mục raw."""

    def __init__(self, base: str, delay: float, ignore_missing_robots: bool = False,
                 accept_language: str | None = None):
        self.session = make_session(accept_language=accept_language)
        self.base, self.delay, self.ignore_missing_robots = base, delay, ignore_missing_robots
        self._robots, self._robots_loaded = None, False

    def robots(self):
        if not self._robots_loaded:
            self._robots = load_robots(self.session, self.base)
            if self._robots is None and not self.ignore_missing_robots:
                raise CrawlError(f"không đọc được {self.base}/robots.txt - dừng để an toàn. Kiểm tra thủ công rồi "
                                 "chạy lại với --ignore-missing-robots nếu chắc chắn.")
            self._robots_loaded = True
        return self._robots

    def get(self, url: str) -> str | None:
        return polite_get(self.session, url, self.delay, self.robots())

    def cached(self, url: str, path: Path, refresh: bool = False) -> str | None:
        """HTML từ cache nếu đã có (trừ khi refresh), không thì tải và lưu lại."""
        if path.exists() and not refresh:
            return path.read_text(encoding="utf-8")
        html = self.get(url)
        if html is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html, encoding="utf-8")
        return html


def config_list(topic, source: str, key: str) -> list:
    """Danh sách `key` trong cấu hình nguồn của nhóm (config/sources/<source>.toml, mục [<nhóm>]; [] nếu không có). Báo lỗi khi viết nhầm thành chuỗi (`"a"` thay vì
    `["a"]`), vì lặp qua chuỗi sẽ gửi một request cho mỗi ký tự."""
    value = topic.config(source).get(key, [])
    if not isinstance(value, list):
        raise CrawlError(f"config/sources/{source}.toml [{topic.id}]: {key} phải là danh sách [...], đang là "
                         f"{value!r}")
    return value


def _same_type(value, default) -> bool:
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def config_option(topic, source: str, options: dict, key: str):
    """Tùy chọn `key` trong cấu hình nguồn của nhóm (config/sources/<source>.toml: khóa cấp gốc = mặc định cho mọi
    nhóm, mục [<nhóm>] ghi đè), mặc định options[key] (OPTIONS của module nguồn); báo lỗi khi sai kiểu."""
    default = options[key]
    value = topic.config(source).get(key, default)
    if not _same_type(value, default):
        raise CrawlError(f"config/sources/{source}.toml [{topic.id}]: {key} = {value!r} sai kiểu (cần giá trị kiểu "
                         f"như {default!r})")
    return value


def section_problems(topic, module) -> list[str]:
    """Lỗi trong cấu hình nguồn của nhóm (config/sources/<NAME>.toml): khóa không có trong CONFIG_KEY / OPTIONS
    (thường do gõ sai), sai kiểu giá trị."""
    options = getattr(module, "OPTIONS", {})
    allowed = [module.CONFIG_KEY, *options]
    where = f"config/sources/{module.NAME}.toml [{topic.id}]"
    out = []
    for key, value in topic.sources.get(module.NAME, {}).items():
        if key not in allowed:
            out.append(f"{where}: không có khóa {key} (có: {', '.join(allowed)})")
        elif key == module.CONFIG_KEY and not isinstance(value, list):
            out.append(f"{where}: {key} phải là danh sách [...], đang là {value!r}")
        elif key in options and not _same_type(value, options[key]):
            out.append(f"{where}: {key} = {value!r} sai kiểu (cần giá trị kiểu như {options[key]!r})")
    return out


def save_docs(topic, name: str, docs: list[dict]) -> Path:
    """Ghi data/<nhóm>/<name>.jsonl (+ .csv), ghi lại toàn bộ: bài bị bỏ khỏi cấu hình của nhóm cũng biến mất khỏi dữ
    liệu."""
    path = topic_source_path(topic.id, name)
    write_jsonl(path, docs)
    export_sections_csv(path)
    print(f"[done] {topic.id}: {len(docs)} tài liệu -> {path} (+ .csv)")
    return path
