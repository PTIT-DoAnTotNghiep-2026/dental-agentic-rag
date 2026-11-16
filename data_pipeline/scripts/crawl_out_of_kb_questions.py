"""
Script cào và làm sạch dữ liệu câu hỏi ứng viên từ các nguồn y tế uy tín (Vinmec, ViHealthQA).
Lưu ý theo quy định của dự án:
- Code chỉ làm nhiệm vụ CÀO, LÀM SẠCH VĂN BẢN (bỏ HTML, chuẩn hóa khoảng trắng) và LƯU METADATA.
- Toàn bộ việc thẩm định, đọc hiểu y khoa và gán nhãn ROUTE do con người/chuyên gia đọc và phân loại thủ công.

Sử dụng:
    python scripts/crawl_out_of_kb_questions.py
"""
import csv
import io
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
OUTPUT_DIR = DATA_DIR / "question"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}

# 1. Danh sách các bài viết / câu hỏi Q&A trực tiếp từ Vinmec (chuyên đề ngoài 5 nhóm bệnh)
VINMEC_QA_PATHS = [
    # Nhổ răng khôn / răng số 8
    "/vie/bai-viet/nuot-phai-mau-sau-khi-nho-rang-co-sao-khong-vi",
    "/vie/bai-viet/chay-mau-sau-nho-rang-nguyen-nhan-va-xu-tri-vi",
    "/vie/bai-viet/nhung-viec-khong-nen-lam-sau-khi-nho-rang-khon-vi",
    "/vie/bai-viet/sau-khi-nho-rang-khon-bao-lau-thi-het-dau-vi",
    "/vie/bai-viet/nhung-thuc-pham-nao-nen-sau-khi-nho-rang-khon-vi",
    "/vie/bai-viet/nho-rang-khon-co-nguy-hiem-khong-vi",
    "/vie/bai-viet/co-nen-nho-rang-khon-khi-dang-cho-con-bu-khong-vi",
    "/vie/bai-viet/co-nen-nho-rang-khon-khi-dang-mang-thai-khong-vi",
    "/vie/bai-viet/nhuc-dau-sau-khi-nho-rang-khon-co-sao-khong-vi",
    "/vie/bai-viet/nho-rang-khon-bi-sung-ma-co-sao-khong-vi",
    # Niềng răng / Chỉnh nha
    "/vie/bai-viet/nieng-rang-co-phai-nho-rang-khong-vi",
    "/vie/bai-viet/nieng-rang-co-lam-thay-doi-khuon-mat-khong-vi",
    "/vie/bai-viet/nieng-rang-co-dau-khong-giai-doan-nao-dau-nhat-vi",
    "/vie/bai-viet/thoi-gian-nieng-rang-mat-bao-lau-vi",
    "/vie/bai-viet/bung-mac-cai-khi-nieng-rang-phai-lam-sao-vi",
    # Trồng răng Implant & Phục hình
    "/vie/bai-viet/implant-nha-khoa-bi-dao-thai-nguyen-nhan-va-cach-khac-phuc-vi",
    "/vie/bai-viet/trong-rang-implant-co-dau-khong-vi",
    "/vie/bai-viet/trong-rang-implant-mat-bao-lau-vi",
    "/vie/bai-viet/trong-rang-implant-co-ben-khong-vi",
    "/vie/bai-viet/boc-rang-su-co-ben-khong-vi",
    "/vie/bai-viet/sau-khi-boc-rang-su-bi-e-buot-cach-nao-de-giam-vi",
    # Tẩy trắng răng & Nhiệt miệng & Khớp thái dương hàm
    "/vie/bai-viet/tay-trang-rang-co-hai-men-rang-khong-vi",
    "/vie/bai-viet/tay-trang-rang-giu-duoc-bao-lau-vi",
    "/vie/bai-viet/hay-bi-nhiet-mieng-la-thieu-chat-gi-vi",
    "/vie/bai-viet/nhiet-mieng-keo-dai-co-phai-ung-thu-khong-vi",
    "/vie/bai-viet/viem-khop-thai-duong-ham-nhung-dieu-can-biet-vi",
    "/vie/bai-viet/ha-mieng-bi-keu-o-quai-ham-la-benh-gi-vi",
    # Cấp cứu / chấn thương
    "/vie/bai-viet/gay-me-noi-khi-quan-phau-thuat-gay-xuong-ham-duoi-vi",
    "/vie/bai-viet/xu-tri-khi-tre-bi-nga-gay-rang-lung-lay-rang-vi",
    "/vie/bai-viet/nut-xuong-ham-co-can-phau-thuat-khong-vi",
]

VIHEALTHQA_TEST_URL = "https://huggingface.co/datasets/tarudesu/ViHealthQA/raw/main/test.csv"
VIHEALTHQA_TRAIN_URL = "https://huggingface.co/datasets/tarudesu/ViHealthQA/raw/main/train.csv"


def clean_text(text: str) -> str:
    """Loại bỏ ký tự thừa, HTML tags, chuẩn hóa khoảng trắng."""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def crawl_vinmec_articles() -> list[dict]:
    """Cào các bài viết / câu hỏi nha khoa ngoài kho và chuyên khoa từ Vinmec."""
    results = []
    print(f"[Vinmec] Bắt đầu cào {len(VINMEC_QA_PATHS)} trang từ Vinmec...")
    session = requests.Session()
    session.headers.update(HEADERS)

    for idx, path in enumerate(VINMEC_QA_PATHS, 1):
        url = f"https://www.vinmec.com{path}"
        try:
            time.sleep(0.5)
            r = session.get(url, timeout=12)
            if r.status_code != 200:
                print(f"  [{idx}/{len(VINMEC_QA_PATHS)}] [Warn] HTTP {r.status_code}: {url}")
                continue

            soup = BeautifulSoup(r.text, "html.parser")
            h1 = soup.find("h1")
            title = clean_text(h1.get_text()) if h1 else ""

            meta_desc = soup.find("meta", attrs={"name": "description"})
            desc = clean_text(meta_desc["content"]) if meta_desc and "content" in meta_desc.attrs else ""

            # Trích xuất nội dung bài
            main = soup.select_one("#main-article") or soup.select_one(".content_detail_sick")
            body_p = [clean_text(p.get_text()) for p in main.find_all("p")] if main else []
            body_text = " ".join([p for p in body_p if len(p) > 20])

            # Thời gian và chuyên mục
            time_tag = soup.find("time") or soup.select_one(".post-date")
            date_str = clean_text(time_tag.get_text()) if time_tag else datetime.now().strftime("%Y-%m-%d")

            results.append({
                "source": "Vinmec",
                "url": url,
                "title": title,
                "description": desc,
                "body_preview": body_text[:400],
                "crawled_at": datetime.now().isoformat(),
                "license": "Bản quyền Vinmec - Nghiên cứu & Học tập",
            })
            print(f"  [{idx}/{len(VINMEC_QA_PATHS)}] [OK] {title[:60]}")
        except Exception as e:
            print(f"  [{idx}/{len(VINMEC_QA_PATHS)}] [Error] {url}: {e}")

    return results


def crawl_vihealthqa_records(max_records: int = 150) -> list[dict]:
    """Cào các mẫu hỏi đáp y khoa uy tín từ ViHealthQA (nguồn Vinmec, HelloBacsi có bác sĩ trả lời)."""
    results = []
    print("[ViHealthQA] Tải tập dữ liệu ViHealthQA từ Hugging Face...")
    try:
        r = requests.get(VIHEALTHQA_TEST_URL, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            print(f"[ViHealthQA] HTTP {r.status_code}")
            return results

        reader = csv.DictReader(io.StringIO(r.text))
        count = 0
        for row in reader:
            qid = row.get("id")
            q_text = clean_text(row.get("question", ""))
            ans_text = clean_text(row.get("answer", ""))
            link = row.get("link", "").strip()

            if not q_text or len(q_text) < 10:
                continue

            results.append({
                "source": "ViHealthQA",
                "id": f"vihealthqa_{qid}",
                "url": link,
                "title": q_text,
                "answer_preview": ans_text[:300],
                "crawled_at": datetime.now().isoformat(),
                "license": "ViHealthQA (KSEM 2022) / Research",
            })
            count += 1
            if count >= max_records:
                break

        print(f"[ViHealthQA] Đã lấy thành công {len(results)} câu hỏi ứng viên.")
    except Exception as e:
        print(f"[ViHealthQA] Lỗi tải: {e}")

    return results


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    raw_file = OUTPUT_DIR / "raw_candidates.jsonl"

    print("=== BẮT ĐẦU CÀO DỮ LIỆU CÂU HỎI ỨNG VIÊN ===")
    vinmec_items = crawl_vinmec_articles()
    vihealth_items = crawl_vihealthqa_records(max_records=200)

    all_raw = vinmec_items + vihealth_items
    print(f"\nTổng số bản ghi thô thu thập được: {len(all_raw)}")

    with open(raw_file, "w", encoding="utf-8") as f:
        for item in all_raw:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    print(f"Đã lưu danh sách thô vào: {raw_file}")


if __name__ == "__main__":
    main()
