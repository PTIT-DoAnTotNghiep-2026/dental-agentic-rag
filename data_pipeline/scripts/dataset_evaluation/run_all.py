"""Chạy toàn bộ phép đo đánh giá chất lượng dữ liệu. Chỉ đọc data/; không ghi vào data/, không chạy crawl / process / stats.

Cách dùng (trong thư mục data_pipeline/, môi trường ảo đã bật):
    python scripts/dataset_evaluation/run_all.py
    python scripts/dataset_evaluation/run_all.py --out scripts/dataset_evaluation/results/after-fix
    python scripts/dataset_evaluation/run_all.py --data <thư_mục_data_khác>

Kết quả: các tệp JSON / TXT trong thư mục --out (mặc định results/<ngày>_<giờ>/ cạnh script này) và run_log.txt.
Mỗi bước chạy bằng chính trình Python đang dùng, ở chế độ cô lập (-I) và UTF-8 (-X utf8).
"""
import argparse
import os
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA = os.path.normpath(os.path.join(HERE, "..", "..", "data"))

# (tên bước, script và tham số, tệp nhận stdout hoặc None)
STEPS = [
    ("inventory", ["inventory.py", "{data}", "{out}/inventory.json"], None),
    ("relevance", ["relevance.py", "{data}", "{out}/relevance.json"], None),
    ("safety", ["safety.py", "{data}", "{out}/safety.json"], None),
    ("safety_extra", ["safety_extra.py", "{data}", "{out}/safety_extra.json"], None),
    ("chunking", ["chunking.py", "{data}", "{out}/chunking.json"], None),
    ("extra_metrics", ["extra_metrics.py", "{data}", "{out}/extra_metrics.json"], None),
    ("verify_extra", ["verify_extra.py", "{data}", "{out}/verify_extra.json"], None),
    ("dup_survival", ["dup_survival.py", "{data}", "{out}/inventory.json"], "dup_survival.txt"),
    ("lookup", ["lookup.py", "{data}"], "lookup.txt"),
    ("sample", ["sample.py", "{data}", "{out}/sample_docs.txt", "{out}/sample_chunks.txt", "{out}/sample_index.json"], None),
]


def main():
    # Windows ghi stdout bị chuyển hướng (vào tệp, qua pipe) bằng cp1252, không in được tiếng Việt
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=DEFAULT_DATA, help=f"thư mục data (mặc định {DEFAULT_DATA})")
    ap.add_argument("--out", default=os.path.join(HERE, "results", datetime.now().strftime("%Y-%m-%d_%H%M")),
                    help="thư mục ghi kết quả")
    args = ap.parse_args()
    data, out = os.path.abspath(args.data), os.path.abspath(args.out)
    if not os.path.isdir(os.path.join(data, "sau-rang", "processed")):
        sys.exit(f"[lỗi] không thấy {data}/<nhóm>/processed/: cần dữ liệu đã process")
    os.makedirs(out, exist_ok=True)
    log_path = os.path.join(out, "run_log.txt")
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"data: {data}\nout: {out}\nstart: {datetime.now().isoformat(timespec='seconds')}\n")
        for name, cmd, capture in STEPS:
            argv = [sys.executable, "-I", "-X", "utf8", os.path.join(HERE, cmd[0])]
            argv += [a.format(data=data, out=out) for a in cmd[1:]]
            t0 = time.time()
            print(f"[{name}] đang chạy...", flush=True)
            r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
            dt = time.time() - t0
            log.write(f"\n===== {name} ({dt:.0f} s, mã thoát {r.returncode})\n{r.stdout}{r.stderr}")
            if capture:
                with open(os.path.join(out, capture), "w", encoding="utf-8") as f:
                    f.write(r.stdout)
            if r.returncode != 0:
                print(f"[{name}] LỖI (mã {r.returncode}), xem {log_path}\n{r.stderr[-2000:]}")
                sys.exit(r.returncode)
            print(f"[{name}] xong sau {dt:.0f} s")
    print(f"[done] kết quả: {out}")


if __name__ == "__main__":
    main()
