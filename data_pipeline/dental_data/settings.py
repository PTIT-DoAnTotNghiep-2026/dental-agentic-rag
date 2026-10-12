"""Đường dẫn dự án và biến môi trường (.env) dùng chung cho mọi module."""
import functools
import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
TOPICS_DIR = CONFIG_DIR / "topics"
SOURCES_CONFIG_DIR = CONFIG_DIR / "sources"
FILTERS_FILE = CONFIG_DIR / "filters.toml"

load_dotenv(ROOT / ".env")

CONTACT_EMAIL = os.getenv("CONTACT_EMAIL") or "your-email@example.com"
USER_AGENT = f"Mozilla/5.0 (compatible; research-crawler/1.0; contact: {CONTACT_EMAIL})"


@functools.cache
def code_version() -> str:
    """Mã commit git của mã nguồn data_pipeline, thêm "-dirty" nếu có file đã sửa / thêm mà chưa commit; "" nếu không
    có git. Ghi vào dữ liệu crawl và báo cáo process, để biết mỗi phần dữ liệu được tạo bằng phiên bản crawler nào."""
    def git(*cmd):
        return subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True, timeout=10)
    try:
        head = git("rev-parse", "--short", "HEAD")
        if head.returncode:
            return ""
        dirty = git("status", "--porcelain", "--", ".").stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    return head.stdout.strip() + ("-dirty" if dirty else "")


def raw_dir(source: str) -> Path:
    """Dữ liệu gốc (HTML / XML / PDF) của một nguồn, giữ lại để sửa parser mà không phải tải lại."""
    return DATA_DIR / "raw" / source


def topic_source_path(topic_id: str, source: str) -> Path:
    """Tài liệu của một nguồn cho một nhóm bệnh: data/<nhóm>/<nguồn>.jsonl (dataset fine-tune của nhóm)."""
    return DATA_DIR / topic_id / f"{source}.jsonl"


def topic_processed_dir(topic_id: str) -> Path:
    """Kết quả bước process của một nhóm: data/<nhóm>/processed/."""
    return DATA_DIR / topic_id / "processed"
