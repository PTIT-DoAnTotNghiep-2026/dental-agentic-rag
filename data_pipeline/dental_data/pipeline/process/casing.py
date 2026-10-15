"""Bước 2b: đổi dòng viết hoa toàn bộ (tiêu đề bài, heading, tiêu đề mục trong thân bài) về viết thường chữ đầu câu.

Tiêu đề viết hoa toàn bộ ("4. SÂU RĂNG SỮA": tapchiyhoctphcm, qd3108, rhm-trunguong; "DISCUSSION": Europe PMC) tốn gần
gấp đôi số token so với cùng tiêu đề viết thường (tokenizer bge-m3), và khác cách viết của câu hỏi người dùng. Từ viết tắt
được giữ nguyên nếu cùng tài liệu có viết từ đó ở dạng viết hoa trong một dòng không viết hoa toàn bộ ("HIV", "WHO")."""
import re

MIN_LETTERS = 6       # dòng ngắn hơn có thể chỉ là một từ viết tắt ("ĐIỀU", "DMFT")
MIN_UPPER_RATIO = 0.8
MAX_LEN = 200
# phần đánh số đầu dòng giữ nguyên: "4. ", "IV. ", "2.1. ", "a) "
NUMBERING = re.compile(r"^\s*(?:[IVXLC]+|\d+(?:\.\d+)*|[a-zA-Z])[.)]\s+")
# từ, gồm cả từ ghép nối bằng gạch ngang: "CPP-ACP", "LDL-C"
WORD = re.compile(r"\w+(?:-\w+)*")
# dòng trong thân bài có ký hiệu công thức / bảng thì không phải tiêu đề mục: "CH3SH) + ClO2.", "3) CAF+CTG+GIC-R"
FORMULA_CHARS = re.compile(r"[+=→←;_/<>]|\(|\)(?!\s)")


def is_all_caps(line: str) -> bool:
    letters = [ch for ch in line if ch.isalpha()]
    return (len(letters) >= MIN_LETTERS and len(line) <= MAX_LEN
            and sum(ch.isupper() for ch in letters) / len(letters) >= MIN_UPPER_RATIO)


def known_upper(lines) -> set[str]:
    """Từ (>= 2 chữ cái) viết hoa toàn bộ xuất hiện trong các dòng không viết hoa toàn bộ: coi là từ viết tắt."""
    return {w for ln in lines if not is_all_caps(ln) for w in re.findall(r"\w+", ln)
            if len(w) >= 2 and w.isupper() and any(ch.isalpha() for ch in w)}


def fix_all_caps(line: str, keep: set[str], body: bool = False) -> str:
    """Dòng viết hoa toàn bộ -> viết thường, viết hoa chữ cái đầu (sau phần đánh số). Giữ nguyên từ có chữ số ("H2O2")
    và từ trong `keep` (từ ghép giữ nguyên nếu một phần thuộc `keep`). `body`: dòng trong thân bài, bỏ qua dòng có ký
    hiệu công thức."""
    if not is_all_caps(line) or (body and FORMULA_CHARS.search(NUMBERING.sub("", line))):
        return line
    m = NUMBERING.match(line)
    prefix, rest = (line[:m.end()], line[m.end():]) if m else ("", line)

    def lower(w):
        word = w.group(0)
        if any(ch.isdigit() for ch in word) or any(part in keep for part in word.split("-")):
            return word
        return word.lower()

    rest = WORD.sub(lower, rest)
    i = next((k for k, ch in enumerate(rest) if ch.isalpha()), None)
    if i is not None:
        rest = rest[:i] + rest[i].upper() + rest[i + 1:]
    return prefix + rest


def normalize_caps(r: dict) -> dict:
    """Áp fix_all_caps cho tiêu đề, từng cấp heading và từng dòng thân bài của tài liệu (sửa tại chỗ)."""
    lines = [r["title"]]
    for s in r["sections"]:
        lines += s["heading"].split(" > ") + s["text"].split("\n")
    keep = known_upper(lines)
    r["title"] = fix_all_caps(r["title"], keep)
    r["sections"] = [{**s, "heading": " > ".join(fix_all_caps(h, keep) for h in s["heading"].split(" > ")),
                      "text": "\n".join(fix_all_caps(ln, keep, body=True) for ln in s["text"].split("\n"))}
                     for s in r["sections"]]
    return r
