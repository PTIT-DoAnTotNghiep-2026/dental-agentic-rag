"""
Đưa dữ liệu fine-tune embedding của một nhóm bệnh lên dataset riêng tư trên Hugging Face, để notebook molab tải về.

Đầu vào (mặc định trong data_pipeline/data/data_final/):
    finetune/<nhóm>/triplets_train.jsonl
    finetune/<nhóm>/queries_dev.jsonl
    chunk_data/<nhóm>/chunks.jsonl

Đầu ra: dataset <tài khoản>/dental-embedding-finetune, với các file nằm trong thư mục <nhóm>/. Tên tài khoản lấy từ token
đã đăng nhập. Dataset đã tồn tại ở chế độ công khai thì dừng, không tải gì lên.

Cách chạy, trong thư mục finetune/:
    pip install huggingface_hub
    hf auth login
    python scripts/upload_finetune_data.py --dry-run                # chỉ kiểm tra file, không cần mạng
    python scripts/upload_finetune_data.py                          # nhóm hoi-mieng
    python scripts/upload_finetune_data.py --group viem-loi
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data_pipeline" / "data" / "data_final"
REPO_NAME = "dental-embedding-finetune"
GROUPS = ["e-buot", "hoi-mieng", "sau-rang", "viem-loi", "viem-quanh-rang"]


def data_files(root: Path, group: str) -> list[tuple[Path, str]]:
    """(đường dẫn trên máy, đường dẫn trong dataset)."""
    return [
        (root / "finetune" / group / "triplets_train.jsonl", f"{group}/triplets_train.jsonl"),
        (root / "finetune" / group / "queries_dev.jsonl", f"{group}/queries_dev.jsonl"),
        (root / "chunk_data" / group / "chunks.jsonl", f"{group}/chunks.jsonl"),
    ]


def main():
    p = argparse.ArgumentParser(description="Đưa dữ liệu fine-tune của một nhóm bệnh lên Hugging Face")
    p.add_argument("--group", default="hoi-mieng", choices=GROUPS, help="nhóm bệnh (mặc định hoi-mieng)")
    p.add_argument("--data", type=Path, default=ROOT, help=f"thư mục dữ liệu (mặc định {ROOT})")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra file, không tải lên")
    args = p.parse_args()

    files = data_files(args.data, args.group)
    missing = [str(local) for local, _ in files if not local.is_file()]
    if missing:
        raise SystemExit("không thấy file:\n  " + "\n  ".join(missing))
    for local, remote in files:
        print(f"{remote}  ({local.stat().st_size / 1e6:.1f} MB)")
    if args.dry_run:
        return

    from huggingface_hub import HfApi

    api = HfApi()
    repo = f"{api.whoami()['name']}/{REPO_NAME}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:  # create_repo không đổi chế độ của dataset đã có
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private trên Hugging Face rồi chạy lại")
    for local, remote in files:
        print("tải lên", remote, flush=True)
        api.upload_file(path_or_fileobj=str(local), path_in_repo=remote, repo_id=repo, repo_type="dataset")
    print(f"xong: https://huggingface.co/datasets/{repo}")


if __name__ == "__main__":
    main()
