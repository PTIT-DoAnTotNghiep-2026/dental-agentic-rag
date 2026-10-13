"""Dựng vi_syllables.txt (cạnh file này): các âm tiết tiếng Việt xuất hiện từ 2 lần trở lên trong văn bản sạch đã crawl.

Dùng cho spacing.fix_split_diacritics (ghép lại chữ có dấu bị tách khỏi từ). Văn bản nguồn phải không bị lỗi tách
chữ: Vinmec, và phần toàn văn PDF của Tạp chí Y học TP.HCM (không lấy phần Tóm tắt, vì chính phần đó bị lỗi).

    python -m dental_data.sources.tapchiyhoctphcm.build_syllables
"""
import glob
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # data_pipeline/
OUT = HERE / "vi_syllables.txt"
WORD = re.compile(r"[^\W\d_]+")
MIN_COUNT = 2
MAX_LEN = 7
# cấu trúc âm tiết (phụ âm đầu + vần, không xét dấu thanh): loại mảnh "ph", "n", "c" lọt vào từ ký hiệu / từ tiếng Anh
ONSET = r"(?:ngh|ng|nh|ph|th|tr|ch|kh|gh|gi|qu|[bcdđghklmnpqrstvx])?"
OPEN_RIME = r"iêu|yêu|uôi|ươi|ươu|uai|uay|uây|oai|oay|oeo|ia|ya|ua|ưa|ai|ao|au|ay|âu|ây|eo|êu|iu|oi|ôi|ơi|ui|ưi|ưu"
CLOSED_RIME = r"(?:uyê|iê|yê|uô|ươ|oa|oă|oe|uê|uy|uâ|[aăâeêioôơuưy])(?:ch|ng|nh|[cmnpt])?"
STRUCTURE = re.compile(rf"^{ONSET}(?:{OPEN_RIME}|{CLOSED_RIME})$")
NOT_WORDS = {"gi"}  # g + i khớp cấu trúc nhưng không phải âm tiết: "GI" (gingival index) viết thường


TONE_MARKS = "̣̀́̃̉"  # huyền, sắc, ngã, hỏi, nặng (không gồm dấu mũ, dấu móc, dấu trăng)


def without_tone(word: str) -> str:
    nfd = unicodedata.normalize("NFD", word)
    return unicodedata.normalize("NFC", "".join(c for c in nfd if c not in TONE_MARKS))


def clean_sections(path: str):
    for line in open(path, encoding="utf-8"):
        doc = json.loads(line)
        for s in doc["sections"]:
            if doc["source"] == "tapchiyhoctphcm" and (not doc.get("has_fulltext") or s["heading"] == "Tóm tắt"):
                continue
            yield s["text"]


def main():
    counts = Counter()
    paths = glob.glob(str(ROOT / "data" / "*" / "vinmec.jsonl")) + glob.glob(str(ROOT / "data" / "*" / "tapchiyhoctphcm.jsonl"))
    for path in paths:
        for text in clean_sections(path):
            for w in WORD.findall(unicodedata.normalize("NFC", text).lower()):
                if len(w) <= MAX_LEN:
                    counts[w] += 1
    words = sorted(w for w, n in counts.items()
                   if n >= MIN_COUNT and w not in NOT_WORDS
                   and STRUCTURE.match(without_tone(w)))
    OUT.write_text("\n".join(words) + "\n", encoding="utf-8")
    print(f"[done] {len(words)} âm tiết -> {OUT}")


if __name__ == "__main__":
    main()
