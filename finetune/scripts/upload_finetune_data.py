"""
Đưa dữ liệu fine-tune embedding (bộ tách ngôn ngữ) của các nhóm bệnh lên dataset riêng tư trên Hugging Face, để notebook
molab tải về.

Đầu vào (mặc định trong data_pipeline/data/data_final/):
    finetune_embedding_lang_split/<nhóm>/triplets_train.jsonl   query_vi ghép đoạn tiếng Việt, query_en ghép đoạn tiếng Anh
    finetune_embedding_lang_split/<nhóm>/queries_dev.jsonl
    finetune_embedding_lang_split/<nhóm>/queries_test.jsonl
    finetune_embedding_lang_split/<nhóm>/build.json, mining.json
    chunk_data/<nhóm>/chunks.jsonl

Đầu ra: dataset <tài khoản>/dental-embedding-finetune, các file nằm trong thư mục <nhóm>/. Mỗi nhóm là một commit: file
cùng tên được ghi đè, kết quả của lần huấn luyện trước trên dữ liệu cũ bị xóa (<nhóm>/finetune_report.json và vector chunk
emb/bge-m3-ft-<nhóm>/), để benchmark không dùng nhầm vector của mô hình cũ. Phiên bản cũ vẫn xem được qua tag đã gắn bằng
save_finetune_run.py. Tên tài khoản lấy từ token đã đăng nhập. Dataset đã tồn tại ở chế độ công khai thì dừng, không tải gì
lên.

Cách chạy, trong thư mục finetune/:
    pip install huggingface_hub
    hf auth login
    python scripts/upload_finetune_data.py --group all --dry-run    # chỉ kiểm tra file, không cần mạng
    python scripts/upload_finetune_data.py --group all
    python scripts/upload_finetune_data.py --group viem-loi
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data_pipeline" / "data" / "data_final"
SPLIT_DIR = "finetune_embedding_lang_split"
REPO_NAME = "dental-embedding-finetune"
GROUPS = ["e-buot", "hoi-mieng", "sau-rang", "viem-loi", "viem-quanh-rang"]
SPLIT_FILES = ["triplets_train.jsonl", "queries_dev.jsonl", "queries_test.jsonl", "build.json", "mining.json"]


def data_files(root: Path, group: str, split_dir: str = SPLIT_DIR) -> list[tuple[Path, str]]:
    """(đường dẫn trên máy, đường dẫn trong dataset)."""
    return ([(root / split_dir / group / name, f"{group}/{name}") for name in SPLIT_FILES]
            + [(root / "chunk_data" / group / "chunks.jsonl", f"{group}/chunks.jsonl")])


def stale_files(remote: list[str], group: str, keep: set[str]) -> list[str]:
    """File trên dataset thuộc nhóm nhưng không có trong lần tải này: dữ liệu và kết quả huấn luyện của bộ cũ."""
    return sorted(f for f in remote if f not in keep
                  and (f.startswith(f"{group}/") or f.startswith(f"emb/bge-m3-ft-{group}/")))


def main():
    p = argparse.ArgumentParser(description="Đưa dữ liệu fine-tune embedding lên Hugging Face, ghi đè dữ liệu cũ")
    p.add_argument("--group", default="all", choices=GROUPS + ["all"], help="nhóm bệnh (mặc định all)")
    p.add_argument("--data", type=Path, default=ROOT, help=f"thư mục dữ liệu (mặc định {ROOT})")
    p.add_argument("--split-dir", default=SPLIT_DIR, help=f"thư mục con chứa dữ liệu của nhóm (mặc định {SPLIT_DIR})")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra file, không tải lên")
    args = p.parse_args()

    groups = GROUPS if args.group == "all" else [args.group]
    plan = {g: data_files(args.data, g, args.split_dir) for g in groups}
    missing = [str(local) for files in plan.values() for local, _ in files if not local.is_file()]
    if missing:
        raise SystemExit("không thấy file:\n  " + "\n  ".join(missing))
    for files in plan.values():
        for local, remote in files:
            print(f"{remote}  ({local.stat().st_size / 1e6:.1f} MB)")
    if args.dry_run:
        return

    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi

    api = HfApi()
    repo = f"{api.whoami()['name']}/{REPO_NAME}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:  # create_repo không đổi chế độ của dataset đã có
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private trên Hugging Face rồi chạy lại")
    remote_files = api.list_repo_files(repo, repo_type="dataset")
    for group, files in plan.items():
        keep = {remote for _, remote in files}
        delete = stale_files(remote_files, group, keep)
        ops = ([CommitOperationAdd(path_in_repo=remote, path_or_fileobj=str(local)) for local, remote in files]
               + [CommitOperationDelete(path_in_repo=f) for f in delete])
        print(f"tải lên {group}: {len(files)} file" + (f", xóa {len(delete)} file cũ: {', '.join(delete)}" if delete else ""),
              flush=True)
        api.create_commit(repo, operations=ops, repo_type="dataset",
                          commit_message=f"{group}: language-split embedding data ({args.split_dir})")
    print(f"xong: https://huggingface.co/datasets/{repo}")


if __name__ == "__main__":
    main()
