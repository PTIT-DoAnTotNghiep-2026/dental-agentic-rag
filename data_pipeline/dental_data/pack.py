"""
Chuyển dữ liệu theo nguồn giữa các máy: đóng gói dữ liệu của một nguồn ở mọi nhóm, giải nén vào data/ của máy khác rồi
chạy process. Tên file dữ liệu của mỗi nguồn khác nhau (data/<nhóm>/<nguồn>.jsonl), nên giải nén gói của
nhiều nguồn chồng lên nhau không ghi đè dữ liệu của nguồn khác.

    pack <nguồn> [--with-raw]   -> data/packs/<nguồn>.zip: <nhóm>/<nguồn>.jsonl + .csv của mọi nhóm (+ raw/<nguồn>/)
    unpack <file.zip>           giải nén vào data/
"""
import zipfile
from pathlib import Path

from .settings import DATA_DIR


class PackError(ValueError):
    pass


def pack(source: str, with_raw: bool = False, data_dir: Path | None = None) -> tuple[Path, int]:
    """Đóng gói dữ liệu một nguồn; trả về (đường dẫn file zip, số file)."""
    data_dir = data_dir or DATA_DIR
    files = sorted(p for ext in ("jsonl", "csv") for p in data_dir.glob(f"*/{source}.{ext}"))
    if not files:
        raise PackError(f"chưa có dữ liệu của nguồn {source} (data/<nhóm>/{source}.jsonl); chạy crawl trước")
    if with_raw:
        files += sorted(p for p in (data_dir / "raw" / source).rglob("*") if p.is_file())
    out = data_dir / "packs" / f"{source}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(data_dir).as_posix())
    return out, len(files)


def unpack(archive: Path, data_dir: Path | None = None) -> list[str]:
    """Giải nén một gói vào data/; trả về danh sách file dữ liệu (không tính raw/)."""
    data_dir = data_dir or DATA_DIR
    archive = Path(archive)
    if not archive.exists():
        raise PackError(f"không thấy {archive}")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        bad = [n for n in names if n.startswith(("/", "\\")) or ".." in Path(n).parts]
        if bad:
            raise PackError(f"{archive}: đường dẫn không hợp lệ trong gói: {', '.join(bad[:3])}")
        z.extractall(data_dir)
    return [n for n in names if not n.startswith("raw/")]


def add_arguments(sub):
    p = sub.add_parser("pack", help="đóng gói dữ liệu một nguồn ở mọi nhóm -> data/packs/<nguồn>.zip")
    p.add_argument("source", help="tên nguồn (xem python -m dental_data list)")
    p.add_argument("--with-raw", action="store_true", help="kèm HTML / XML / PDF gốc trong data/raw/<nguồn>/")
    p = sub.add_parser("unpack", help="giải nén gói dữ liệu của một nguồn vào data/")
    p.add_argument("archive", help="đường dẫn file .zip")
