"""
Đưa dữ liệu fine-tune LLM điều phối lên dataset riêng tư trên Hugging Face, để notebook molab tải về.

Đầu vào (mặc định trong data_pipeline/data/data_final/finetune_llm/):
    sft/sft_train.jsonl, sft/sft_dev.jsonl
    test/route_test.jsonl, test/safety_test.jsonl, test/check_test.jsonl, test/answer_test.jsonl
    split_report.json

Đầu ra: dataset <tài khoản>/dental-orchestrator-sft, giữ nguyên đường dẫn tương đối như trên. Tên tài khoản lấy từ token
đã đăng nhập. Dataset đã tồn tại ở chế độ công khai thì dừng, không tải gì lên.

Cách chạy, trong thư mục finetune/:
    pip install huggingface_hub
    hf auth login
    python scripts/upload_orchestrator_data.py --dry-run     # chỉ kiểm tra file, không cần mạng
    python scripts/upload_orchestrator_data.py
"""
import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data_pipeline" / "data" / "data_final" / "finetune_llm"
REPO_NAME = "dental-orchestrator-sft"
FILES = [
    "sft/sft_train.jsonl",
    "sft/sft_dev.jsonl",
    "test/route_test.jsonl",
    "test/safety_test.jsonl",
    "test/check_test.jsonl",
    "test/answer_test.jsonl",
    "split_report.json",
]


def check_jsonl(path: Path) -> Counter:
    """Mỗi dòng phải có messages system/user/assistant và meta.task; trả về số mẫu theo tác vụ."""
    tasks = Counter()
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            row = json.loads(line)
            roles = [m["role"] for m in row["messages"]]
            if roles != ["system", "user", "assistant"]:
                raise SystemExit(f"{path.name}:{i}: thứ tự vai không đúng {roles}")
            tasks[row["meta"]["task"]] += 1
    return tasks


def main():
    p = argparse.ArgumentParser(description="Đưa dữ liệu fine-tune LLM điều phối lên Hugging Face")
    p.add_argument("--data", type=Path, default=ROOT, help=f"thư mục dữ liệu (mặc định {ROOT})")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra file, không tải lên")
    args = p.parse_args()

    missing = [f for f in FILES if not (args.data / f).is_file()]
    if missing:
        raise SystemExit("không thấy file:\n  " + "\n  ".join(str(args.data / f) for f in missing))
    for f in FILES:
        path = args.data / f
        detail = dict(check_jsonl(path)) if f.endswith(".jsonl") else ""
        print(f"{f}  ({path.stat().st_size / 1e6:.1f} MB)  {detail}")
    if args.dry_run:
        return

    from huggingface_hub import HfApi

    api = HfApi()
    repo = f"{api.whoami()['name']}/{REPO_NAME}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:  # create_repo không đổi chế độ của dataset đã có
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private trên Hugging Face rồi chạy lại")
    for f in FILES:
        print("tải lên", f, flush=True)
        api.upload_file(path_or_fileobj=str(args.data / f), path_in_repo=f, repo_id=repo, repo_type="dataset")
    print(f"xong: https://huggingface.co/datasets/{repo}")


if __name__ == "__main__":
    main()
