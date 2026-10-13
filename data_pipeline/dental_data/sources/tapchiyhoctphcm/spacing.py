"""
Ghép lại chữ có dấu bị tách khỏi từ trong tóm tắt HTML của Tạp chí Y học TP.HCM ("Đ á nh gi á" -> "Đánh giá").

Danh sách âm tiết vi_syllables.txt dựng bằng: python -m dental_data.sources.tapchiyhoctphcm.build_syllables
"""
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

# Danh sách âm tiết tiếng Việt thật sự xuất hiện trong văn bản sạch đã crawl (build_syllables.py), dùng để
# nhận ra mảnh chữ bị tách: "gi" và "á" không phải âm tiết, ghép lại thành "giá" thì phải.
SYLLABLES_FILE = Path(__file__).with_name("vi_syllables.txt")
_WORD_TOKEN = re.compile(r"^([(\[\"“']*)([^\W\d_]+)([,.;:)\]!?\"”']*)$")
_MAX_PIECES = 4


@lru_cache(maxsize=1)
def syllables() -> frozenset[str]:
    return frozenset(SYLLABLES_FILE.read_text(encoding="utf-8").split())


def _starts_with_accent(piece: str) -> bool:
    """Mảnh mở đầu bằng chữ cái mang dấu (á, ác, ệ...): chữ có dấu bị tách khỏi phần đầu của từ."""
    return any(unicodedata.combining(c) for c in unicodedata.normalize("NFD", piece[:1]))


def _mergeable(pieces: list[str], phrase_start: bool) -> bool:
    """Nhóm mảnh liền nhau có phải một từ bị tách: ghép lại là âm tiết có thật, có mảnh không tự là âm tiết, có mảnh mở
    đầu bằng chữ có dấu. Chữ hoa chỉ ở đầu nhóm và chỉ khi nhóm mở đầu cụm ("Đ á nh gi á"), không phải giữa câu
    ("vitamin D ở trẻ", "độ C")."""
    joined = "".join(pieces)
    known = syllables()
    if not (joined.lower() in known and any(p.lower() not in known for p in pieces)
            and any(_starts_with_accent(p) for p in pieces)):
        return False
    if any(c.isupper() for c in joined[1:]):
        return False
    return phrase_start or not joined[0].isupper()


def _rejoin_run(run: list[tuple[str, str, str]], run_start: bool) -> list[tuple[str, str, str]]:
    """Chọn cách ghép các mảnh liên tiếp: ít mảnh không phải âm tiết nhất, rồi ít nhóm nhất."""
    n = len(run)
    known = syllables()
    inf = (10 ** 9, 0)
    best = [inf] * (n + 1)
    best[0], back = (0, 0), [0] * (n + 1)
    for i in range(n):
        if best[i] == inf:
            continue
        for k in range(1, min(_MAX_PIECES, n - i) + 1):
            pieces = [run[j][1] for j in range(i, i + k)]
            if k == 1:
                cost = 0 if pieces[0].lower() in known else 5
            elif _mergeable(pieces, run_start and i == 0):
                cost = 0
            else:
                continue
            cand = (best[i][0] + cost, best[i][1] + 1)
            if cand < best[i + k]:
                best[i + k], back[i + k] = cand, i
    out, end = [], n
    while end > 0:
        start = back[end]
        out.append((run[start][0], "".join(t[1] for t in run[start:end]), run[end - 1][2]))
        end = start
    return out[::-1]


def fix_split_diacritics(text: str) -> str:
    """Ghép lại chữ có dấu bị tách khỏi từ: "Đ á nh gi á" -> "Đánh giá", "th ô ng" -> "thông", "v à" -> "và".

    Chỉ sửa đoạn từ liên tiếp có mảnh mở đầu bằng chữ có dấu; mảnh chỉ được ghép khi kết quả là âm tiết có thật và có
    mảnh không tự là âm tiết, nên từ nước ngoài, số, ký hiệu nguyên vẹn. Số bị tách ("1 24") không sửa."""
    out_lines = []
    for line in text.split("\n"):
        result: list[str] = []
        run: list[tuple[str, str, str]] = []
        run_start = True  # đoạn từ đang gom mở đầu một cụm (đầu dòng, sau dấu . : ; ! ? hoặc dấu mở ngoặc)

        def flush():
            if any(_starts_with_accent(t[1]) for t in run):
                result.extend("".join(p) for p in _rejoin_run(run, run_start))
            else:
                result.extend("".join(p) for p in run)
            run.clear()

        for tok in line.split(" "):
            m = _WORD_TOKEN.match(tok)
            if not m:
                flush()
                result.append(tok)
                run_start = False
                continue
            prefix, core, suffix = m.groups()
            if prefix:
                flush()
            if not run:
                run_start = bool(prefix) or not result or result[-1][-1:] in ".:;!?"
            run.append((prefix, core, suffix))
            if suffix:
                flush()
        flush()
        out_lines.append(" ".join(result))
    return "\n".join(out_lines)
