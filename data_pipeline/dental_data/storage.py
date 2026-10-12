"""Đọc / ghi JSONL và xuất CSV phẳng."""
import csv
import json
import sys
from contextlib import contextmanager
from pathlib import Path


def setup_console():
    """Console Windows (cp1252) không in được tiếng Việt khi chuyển hướng output ra file."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def read_jsonl(path: Path) -> list[dict]:
    """Đọc JSONL, bỏ qua dòng hỏng (lần chạy trước bị ngắt giữa chừng)."""
    out = []
    path = Path(path)
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def write_jsonl(path: Path, records: list[dict]):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


@contextmanager
def append_jsonl(path: Path):
    """Ghi nối từng bản ghi và flush ngay, để dừng giữa chừng không mất bản ghi đã xong."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        def write(rec: dict):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
        yield write


def _cell(v):
    if isinstance(v, list):
        return "; ".join(map(str, v))
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else v


def export_sections_csv(jsonl_path: Path) -> Path:
    """CSV phẳng cho tài liệu: mỗi dòng = một mục trong bài."""
    jsonl_path = Path(jsonl_path)
    csv_path = jsonl_path.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8-sig") as c:
        w = csv.writer(c)
        w.writerow(["id", "source", "url", "title", "lang", "license", "topics", "section", "level", "text"])
        for r in read_jsonl(jsonl_path):
            for s in r["sections"]:
                w.writerow([r["id"], r["source"], r["url"], r["title"], r["lang"], r["license"],
                            _cell(r.get("topics")), s["heading"], s["level"], s["text"]])
    return csv_path


def export_flat_csv(jsonl_path: Path, cols: list[str]) -> Path:
    """CSV phẳng cho bản ghi không có sections (bộ QA, chunks); list nối bằng '; ', dict ghi dạng JSON."""
    jsonl_path = Path(jsonl_path)
    csv_path = jsonl_path.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8-sig") as c:
        w = csv.writer(c)
        w.writerow(cols)
        for r in read_jsonl(jsonl_path):
            w.writerow([_cell(r.get(k)) for k in cols])
    return csv_path
