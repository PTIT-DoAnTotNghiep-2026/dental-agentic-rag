"""
Đưa code cần cho các notebook molab lên dataset riêng tư trên Hugging Face:
    - package của hệ thống system/dental_rag/ (luồng xử lý, Tool 1, Tool 2, LLM điều phối, CSDL hỏi đáp);
    - script đánh giá end-to-end (benchmark_system.py), so sánh cách gộp của Tool 1 (benchmark_fusion.py), benchmark
      nhãn liên quan nhiều mức (benchmark_relevance.py), đánh giá bằng chuyên gia (expert_eval_run.py,
      expert_eval_forms.py);
    - lược đồ PostgreSQL (init.sql ở gốc repo, dùng cho notebooks/eval/chat_demo_molab.ipynb).
Các notebook trong notebooks/eval/ tải những file này về và chạy. Cùng dataset này nhận kết quả đánh giá do notebook
đẩy lên.

Đầu ra: dataset <tài khoản>/dental-system-eval, thư mục code/ (script và init.sql) và code/dental_rag/ (package); ghi đè
bản cũ, bản cũ vẫn xem được trong lịch sử commit. File .py trong code/ không còn thuộc danh sách (vd. code/qa_cache.py
của bản trước khi tách package) bị xóa khỏi dataset. Tên tài khoản lấy từ token đã đăng nhập. Dataset đã tồn tại ở chế
độ công khai thì dừng, không tải gì lên.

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
PACKAGE = HERE.parents[1] / "system" / "dental_rag"
# đường dẫn trong dataset -> file trong repo
FILES = {f"code/{p.name}": p for p in (HERE / "benchmark_system.py", HERE / "benchmark_fusion.py",
                                       HERE / "benchmark_relevance.py", HERE / "expert_eval_run.py",
                                       HERE / "expert_eval_forms.py", HERE.parents[1] / "init.sql")}
FILES |= {f"code/dental_rag/{p.name}": p for p in sorted(PACKAGE.glob("*.py"))}
REPO_NAME = "dental-system-eval"


def main():
    p = argparse.ArgumentParser(description="Đưa script benchmark lên Hugging Face cho notebook molab")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra file, không tải lên")
    args = p.parse_args()

    digests = {}
    if not (PACKAGE / "pipeline.py").exists():
        raise SystemExit(f"không thấy package của hệ thống ở {PACKAGE}")
    for target, script in FILES.items():
        if script.suffix == ".py":
            py_compile.compile(str(script), doraise=True)
        digests[target] = hashlib.sha1(script.read_bytes()).hexdigest()[:12]
        print(f"{target}  ({script.stat().st_size / 1e3:.0f} KB, sha1 {digests[target]})")
    if args.dry_run:
        return

    from huggingface_hub import HfApi

    api = HfApi()
    repo = f"{api.whoami()['name']}/{REPO_NAME}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:  # create_repo không đổi chế độ của dataset đã có
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private trên Hugging Face rồi chạy lại")
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete
    stale = [f for f in api.list_repo_files(repo, repo_type="dataset")
             if f.startswith("code/") and f.endswith(".py") and f not in FILES]
    for f in stale:
        print(f"xóa file cũ: {f}")
    api.create_commit(repo, repo_type="dataset",
                      operations=[CommitOperationAdd(target, str(s)) for target, s in FILES.items()]
                      + [CommitOperationDelete(f) for f in stale],
                      commit_message="benchmark code + dental_rag package",
                      commit_description="\n".join(f"{target} sha1 {d}" for target, d in digests.items()))
    print(f"xong: https://huggingface.co/datasets/{repo}/tree/main/code")


if __name__ == "__main__":
    main()
