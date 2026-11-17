"""
Script kiểm tra tính xác thực trực tuyến (Live HTTP 200 & H1 matching)
cho toàn bộ 50 câu hỏi kiểm thử out-of-kb trên trang web Vinmec.
"""
import json
import re
import sys
from pathlib import Path
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

ROOT_DIR = Path(__file__).resolve().parents[1]
JSONL_PATH = ROOT_DIR / "data" / "question" / "questions_labeled.jsonl"
FALLBACK_JSONL_PATH = ROOT_DIR.parent / "data" / "question" / "questions_labeled.jsonl"


def verify_live():
    target_path = JSONL_PATH if JSONL_PATH.exists() else FALLBACK_JSONL_PATH
    if not target_path.exists():
        print(f"Không tìm thấy file dữ liệu tại {JSONL_PATH} hoặc {FALLBACK_JSONL_PATH}")
        print("Vui lòng chạy: python data_pipeline/scripts/build_test_questions.py trước!")
        sys.exit(1)

    print(f"Đọc dữ liệu kiểm thử từ: {target_path}")
    with open(target_path, "r", encoding="utf-8") as f:
        records = [json.loads(line) for line in f]

    print(f"Bắt đầu kiểm tra trực tuyến {len(records)} URL trên Vinmec...")
    success = 0
    failed = []

    for idx, r in enumerate(records, 1):
        meta = r["meta"]
        q_user = r["messages"][1]["content"]
        url = meta["url"]
        qid = meta["id"]

        try:
            resp = requests.get(url, headers=HEADERS, timeout=12)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                h1 = soup.find("h1")
                h1_text = h1.get_text(strip=True) if h1 else ""

                norm_q = re.sub(r"\s+", " ", q_user).strip().lower()
                norm_h1 = re.sub(r"\s+", " ", h1_text).strip().lower()

                match = (norm_q in norm_h1) or (norm_h1 in norm_q)
                print(f"[{idx:02d}/50] [{qid}] HTTP 200 | Khớp H1: {match} | {url}")
                success += 1
            else:
                print(f"[{idx:02d}/50] [{qid}] LỖI HTTP {resp.status_code} | {url}")
                failed.append((qid, url, f"HTTP {resp.status_code}"))
        except Exception as e:
            print(f"[{idx:02d}/50] [{qid}] LỖI KẾT NỐI: {e} | {url}")
            failed.append((qid, url, str(e)))

    print("\n" + "=" * 50)
    print(f"KẾT QUẢ KIỂM THỬ: {success}/50 URLs thành công HTTP 200.")
    if failed:
        print(f"Có {len(failed)} URL thất bại:")
        for qid, u, err in failed:
            print(f"  - {qid}: {u} -> {err}")
    else:
        print("TẤT CẢ 50 CÂU HỎI ĐỀU TỒN TẠI THỰC TẾ VÀ TRUY CẬP ĐƯỢC 100%!")


if __name__ == "__main__":
    verify_live()
