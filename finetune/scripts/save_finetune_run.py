"""
Lưu lại một lần fine-tune embedding: gắn tag cho dataset và repo mô hình trên Hugging Face, chép báo cáo về máy.

Lần chạy sau ghi đè mô hình và báo cáo của nhóm trên Hugging Face, nên cần chạy lệnh này trước lần chạy tiếp theo. Tag vẫn
trỏ tới đúng phiên bản đã lưu.

Đầu ra: reports/embedding/<lần chạy>/finetune_report.json

Cách chạy, trong thư mục finetune/ (đã đăng nhập bằng hf auth login):
    python scripts/save_finetune_run.py --run hoi-mieng-lr1e-5 --group hoi-mieng --note "2 epoch, batch 16, lr 1e-5"
"""
import argparse
import shutil
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.errors import RepositoryNotFoundError

OUT = Path(__file__).resolve().parents[1] / "reports" / "embedding"
DATA_REPO_NAME = "dental-embedding-finetune"
GROUPS = ["e-buot", "hoi-mieng", "sau-rang", "viem-loi", "viem-quanh-rang"]


def main():
    p = argparse.ArgumentParser(description="Lưu lại một lần fine-tune embedding")
    p.add_argument("--run", required=True, help="tên lần chạy, cũng là tên tag, ví dụ hoi-mieng-lr1e-5")
    p.add_argument("--group", required=True, choices=GROUPS, help="nhóm bệnh")
    p.add_argument("--note", help="ghi chú về lần chạy")
    args = p.parse_args()

    api = HfApi()
    user = api.whoami()["name"]
    data_repo, model_repo = f"{user}/{DATA_REPO_NAME}", f"{user}/bge-m3-ft-{args.group}"

    api.create_tag(data_repo, tag=args.run, tag_message=args.note, repo_type="dataset")
    print(f"đã gắn tag {args.run}: {data_repo}")
    try:
        api.create_tag(model_repo, tag=args.run, tag_message=args.note)
        print(f"đã gắn tag {args.run}: {model_repo}")
    except RepositoryNotFoundError:  # không có epoch nào tốt hơn mô hình gốc thì không có repo mô hình
        print(f"không có repo mô hình {model_repo}: chỉ lưu báo cáo")

    out = OUT / args.run
    out.mkdir(parents=True, exist_ok=True)
    report = hf_hub_download(data_repo, f"{args.group}/finetune_report.json", repo_type="dataset", revision=args.run)
    shutil.copy(report, out / "finetune_report.json")
    print("đã lưu:", out / "finetune_report.json")


if __name__ == "__main__":
    main()
