"""
Đưa script đánh giá end-to-end (benchmark_system.py), script so sánh cách gộp của Tool 1 (benchmark_fusion.py) và
benchmark nhãn liên quan nhiều mức (benchmark_relevance.py), cùng module cache hỏi đáp (qa_cache.py) và lược đồ
PostgreSQL (init.sql ở gốc repo, dùng cho notebooks/chat_demo_molab.ipynb) lên dataset riêng tư trên Hugging Face, để các notebook
molab notebooks/benchmark_system_molab.ipynb và notebooks/benchmark_relevance_molab.ipynb tải về và chạy. Cùng dataset
này nhận kết quả đánh giá do notebook đẩy lên.

Đầu ra: dataset <tài khoản>/dental-system-eval, thư mục code/ (ghi đè bản cũ; bản cũ vẫn xem được trong lịch sử
commit). Tên tài khoản lấy từ token đã đăng nhập. Dataset đã tồn tại ở chế độ công khai thì dừng, không tải gì
lên.

Cách chạy, trong thư mục finetune/:
    pip install huggingface_hub
    hf auth login
    python scripts/upload_benchmark_code.py --dry-run     # chỉ kiểm tra file, không cần mạng
    python scripts/upload_benchmark_code.py
"""
import argparse
import hashlib
import py_compile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = [HERE / "benchmark_system.py", HERE / "benchmark_fusion.py", HERE / "benchmark_relevance.py",
           HERE / "qa_cache.py", HERE.parents[1] / "init.sql"]
REPO_NAME = "dental-system-eval"


def main():
    p = argparse.ArgumentParser(description="Đưa script benchmark lên Hugging Face cho notebook molab")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra file, không tải lên")
    args = p.parse_args()

    digests = {}
    for script in SCRIPTS:
        if script.suffix == ".py":
            py_compile.compile(str(script), doraise=True)
        digests[script] = hashlib.sha1(script.read_bytes()).hexdigest()[:12]
        print(f"code/{script.name}  ({script.stat().st_size / 1e3:.0f} KB, sha1 {digests[script]})")
    if args.dry_run:
        return

    from huggingface_hub import HfApi

    api = HfApi()
    repo = f"{api.whoami()['name']}/{REPO_NAME}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:  # create_repo không đổi chế độ của dataset đã có
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private trên Hugging Face rồi chạy lại")
    from huggingface_hub import CommitOperationAdd
    api.create_commit(repo, repo_type="dataset",
                      operations=[CommitOperationAdd(f"code/{s.name}", str(s)) for s in SCRIPTS],
                      commit_message=", ".join(f"{s.name} sha1 {d}" for s, d in digests.items()))
    print(f"xong: https://huggingface.co/datasets/{repo}/tree/main/code")


if __name__ == "__main__":
    main()
