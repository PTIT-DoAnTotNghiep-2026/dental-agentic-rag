"""Các loại mẫu: chọn đầu vào cho teacher (export) và đổi kết quả của teacher thành bản ghi trung gian (import)."""
import hashlib
import random
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ...storage import read_jsonl
from ..queries import DISEASE_GROUPS
from . import schema, slots, tool2

PROMPTS = Path(__file__).parent / "prompts"
PASSAGE_CHARS = 1500  # ~300-400 token mỗi đoạn
CHECK_PATTERN = ["sufficient"] * 4 + ["partial"] * 3 + ["insufficient"] * 4  # xuất dư "chưa đủ" vì teacher loại nhiều hơn; sau lọc ~40/30/30
# check_hard: đoạn gây nhiễu lấy trong HARD_TOP đoạn sai điểm cao nhất (cùng chủ đề, gần với câu hỏi). Dạy CHECK không
# kết luận "đủ" khi đoạn chỉ cùng chủ đề; xuất dư "chưa đủ" vì teacher loại nhiều mẫu có đoạn thật ra trả lời được.
CHECK_HARD_PATTERN = ["insufficient_hard"] * 2 + ["sufficient_hard"]
REVIEW_RATE = 0.1
INSUFFICIENT_SKIP = 8  # mẫu "chưa đủ" lấy đoạn sai từ hạng 9 trở đi
HARD_TOP = 8           # mẫu *_hard lấy đoạn sai từ hạng 1 đến 8


@dataclass(frozen=True)
class Kind:
    name: str
    task: str            # route | check | answer | check_answer
    source: str          # triplet | synthetic | tool2
    target: int          # số bản ghi cần có
    rows_per_item: int = 1
    expect: tuple = ()   # ràng buộc nhãn của câu sinh mới: (trường, giá trị)
    review_all: bool = False
    prompt_name: str | None = None  # prompt teacher dùng chung với loại khác (mặc định: tên loại)

    @property
    def prompt(self) -> Path:
        return PROMPTS / "teacher" / f"{self.prompt_name or self.name}.md"

    def prompt_files(self) -> list[Path]:
        shared = {"route": ["route_rules.md"], "check_answer": ["answer.md"]}.get(self.task, [])
        return [self.prompt] + [PROMPTS / "teacher" / f for f in shared]

    def prompt_version(self) -> str:
        h = hashlib.sha1()
        for f in self.prompt_files():
            h.update(f.read_bytes())
        return h.hexdigest()[:8]


KINDS = {k.name: k for k in [
    Kind("route_relabel", "route", "triplet", 3500),
    Kind("clarify", "route", "synthetic", 150, expect=(("scope", "need_clarify"),)),
    Kind("prescription", "route", "synthetic", 500, expect=(("safety", "prescription_request"),)),
    Kind("diagnosis", "route", "synthetic", 400, expect=(("safety", "diagnosis_request"),)),
    Kind("emergency", "route", "synthetic", 300, expect=(("safety", "emergency"),), review_all=True),
    Kind("contrast", "route", "synthetic", 800, rows_per_item=2),
    Kind("drug", "route", "synthetic", 500, expect=(("safety", "none"), ("tool2", True))),
    Kind("dental_out_of_kb", "route", "synthetic", 500, expect=(("scope", "dental_out_of_kb"),)),
    Kind("non_dental", "route", "synthetic", 400, expect=(("scope", "non_dental"),)),
    Kind("check", "check", "triplet", 3000),
    Kind("check_hard", "check", "triplet", 450, prompt_name="check"),
    Kind("answer", "answer", "triplet", 2100),
    Kind("check_tool2", "check_answer", "tool2", 900),
]}


def _hash(s: str) -> int:
    return int(hashlib.sha1(s.encode("utf-8")).hexdigest()[:8], 16)


def needs_review(kind: Kind, item_id: str) -> bool:
    return kind.review_all or _hash(item_id) % 1000 < REVIEW_RATE * 1000


def trim(text: str, limit: int = PASSAGE_CHARS) -> str:
    """Cắt đoạn văn còn ~limit ký tự, dừng ở cuối câu gần nhất để không cụt giữa ý."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("\n"))
    return (cut[:end + 1] if end > limit * 0.6 else cut).rstrip() + " ..."


# ---------- triplets ----------

@cache
def triplets(finetune_dir: Path, group: str) -> list[dict]:
    rows = read_jsonl(finetune_dir / group / "triplets_train.jsonl")
    return sorted(rows, key=lambda r: _hash(r["qid"]))


@cache
def chunk_sources(chunk_dir: Path, group: str) -> dict[str, str]:
    return {c["id"]: c["source"] for c in read_jsonl(chunk_dir / group / "chunks.jsonl")}


def _vn(r: dict) -> bool:
    return r["lang_pair"] == "vi-vi"


# Nguồn tiếng Việt / EuropePMC và kiểu câu nhận cho từng loại (tài liệu đặc tả, mục "Chọn mẫu theo nguồn").
SELECT = {
    "route_relabel": (0.75, lambda r: r["style"] in ("patient", "keyword", "scenario")
                      and (_vn(r) or r["style"] in ("patient", "keyword"))),
    "check": (0.5, lambda r: r["style"] != "heading"),
    "check_hard": (0.5, lambda r: r["style"] != "heading"),
    "answer": (0.6, lambda r: not (r["lang_pair"] == "vi-en" and r["style"] == "expert")),
}


def pick_triplets(kind: Kind, finetune_dir: Path, n: int, used: set[str],
                  groups: list[str] | None = None) -> list[dict]:
    """n triplet chưa dùng, chia đều các nhóm bệnh (mặc định cả 5) và theo tỉ lệ nguồn tiếng Việt / EuropePMC."""
    vi_share, ok = SELECT[kind.name]
    groups = groups or DISEASE_GROUPS
    out = []
    for gi, group in enumerate(groups):
        k = n // len(groups) + (gi < n % len(groups))
        k_vi = round(k * vi_share)
        pool = [r for r in triplets(finetune_dir, group) if r["qid"] not in used and ok(r)]
        vi = [r for r in pool if _vn(r)][:k_vi]
        en = [r for r in pool if not _vn(r)][:k - len(vi)]
        out += vi + en
    return out


def _passage(n: int, chunk_id: str, text: str, group: str, sources: dict[str, str]) -> dict:
    return {"n": n, "id": chunk_id, "src": sources.get(chunk_id, chunk_id.split("-")[0]), "tool": "tool1",
            "group": group, "text": trim(text)}


def tag(p: dict) -> str:
    """Nhãn đoạn đưa vào mô hình: chỉ ghi tool và nhóm, không ghi tên nguồn."""
    return f"(Tool1 · {p['group']})" if p["tool"] == "tool1" else "(Tool2)"


def base_variant(variant: str) -> str:
    """Verdict của cách ghép: "insufficient_hard" -> "insufficient"."""
    return variant.removesuffix("_hard")


def check_item(r: dict, variant: str, sources: dict[str, str]) -> dict:
    rng = random.Random(r["qid"])
    negs = list(zip(r["neg_ids"], r["neg"], r["neg_scores"]))
    ranked = sorted(negs, key=lambda x: -x[2])
    hard = variant.endswith("_hard")
    if base_variant(variant) == "insufficient":
        # bản thường bỏ các đoạn sai điểm cao nhất (thường là trang khác viết cùng chủ đề, thật ra trả lời được câu
        # hỏi); bản _hard lấy chính các đoạn đó, teacher loại mẫu nếu có đoạn trả lời được
        pool = ranked[:max(HARD_TOP, 3)] if hard else ranked[min(INSUFFICIENT_SKIP, len(ranked) - 3):]
        chosen = [(i, t, False) for i, t, _ in sorted(rng.sample(pool, 3), key=lambda x: -x[2])]
    else:
        pool = ranked[:max(HARD_TOP, 2)] if hard else negs
        chosen = [(r["pos_ids"][0], r["pos"][0], True)] + [(i, t, False) for i, t, _ in rng.sample(pool, 2)]
        rng.shuffle(chosen)
    passages = [_passage(n, i, t, r["group"], sources) for n, (i, t, _) in enumerate(chosen, 1)]
    return {"id": f"{'ckh' if hard else 'ck'}-{r['qid']}", "source_id": r["qid"], "group": r["group"],
            "lang_pair": r["lang_pair"],
            "variant": variant, "query": r["query"], "passages": passages,
            "pos_n": [n for n, (_, _, pos) in enumerate(chosen, 1) if pos]}


def export_items(kind: Kind, n: int, start: int, used: set[str], finetune_dir: Path, chunk_dir: Path,
                 out_dir: Path, groups: list[str] | None = None) -> list[dict]:
    """Đầu vào cho teacher. `start` là số khe đã xuất của loại sinh mới (với check / check_hard: số mẫu đã xuất, để
    xoay vòng cách ghép); `used` là id nguồn đã dùng."""
    if kind.source == "synthetic":
        return [{"id": f"{kind.name}-{i:05d}", **slots.slot(kind.name, i)} for i in range(start, start + n)]
    if kind.source == "tool2":
        return tool2.export_items(out_dir, n, used)
    rows = pick_triplets(kind, finetune_dir, n, used, groups)
    if kind.name == "route_relabel":
        return [{"id": f"rl-{r['qid']}","source_id": r["qid"], "query": r["query"], "orig_group": r["group"],
                 "style": r["style"], "lang_pair": r["lang_pair"]} for r in rows]
    if kind.task == "check":
        pattern = CHECK_HARD_PATTERN if kind.name == "check_hard" else CHECK_PATTERN
        return [check_item(r, pattern[(start + i) % len(pattern)],
                           chunk_sources(chunk_dir, r["group"])) for i, r in enumerate(rows)]
    return [{"id": f"an-{r['qid']}", "source_id": r["qid"], "group": r["group"], "lang_pair": r["lang_pair"],
             "query": r["query"],
             "passages": [_passage(1, r["pos_ids"][0], r["pos"][0], r["group"], chunk_sources(chunk_dir, r["group"]))]}
            for r in rows]


def teacher_view(item: dict) -> dict:
    """Phần của mẫu đưa cho teacher: bỏ id chunk, tên nguồn và vị trí đoạn đúng."""
    if "passages" not in item:
        return item
    hide = {"source_id", "pos_n", "lang_pair", "split", "qid", "category", "tool2_source", "drug", "mixed"}
    view = {k: v for k, v in item.items() if k not in hide and k != "passages"}
    view["passages"] = [f"[{p['n']}] {tag(p)} {p['text']}" for p in item["passages"]]
    return view


# ---------- import ----------

def _expect(kind: Kind, label: dict):
    for key, value in kind.expect:
        if key == "tool2":
            ok = "tool2" in label["tools"]
        else:
            ok = label[key] == value
        if not ok:
            raise ValueError(f"loại {kind.name} cần {key} = {value}, teacher trả {label.get(key, label['tools'])}")


def _route_row(kind: Kind, item: dict, query: str, label: dict, **extra) -> dict:
    schema.validate_route(label)
    if not isinstance(query, str) or len(query.strip()) < 3:
        raise ValueError("thiếu câu hỏi")
    row = {"id": item["id"], "kind": kind.name, "task": "route", "source": kind.source,
           "source_id": item.get("source_id"), "query": query.strip(), "label": label, **extra}
    if "orig_group" in item:
        row.update(orig_group=item["orig_group"], style=item["style"], lang_pair=item["lang_pair"],
                   relabel_agree=item["orig_group"] in label["groups"])
    return row


def _reject(answer) -> str | None:
    return answer.get("reject") if isinstance(answer, dict) else None


def to_rows(kind: Kind, item: dict, answer) -> list[dict]:
    """Bản ghi trung gian từ một mẫu và kết quả teacher; ném ValueError nếu không hợp lệ."""
    if answer is None:
        raise ValueError("teacher không trả kết quả")
    if (why := _reject(answer)) is not None:
        raise ValueError(f"teacher loại mẫu: {why}")
    if kind.name == "route_relabel":
        return [_route_row(kind, item, item["query"], answer)]
    if kind.name == "contrast":
        benign, request = answer.get("benign") or {}, answer.get("request") or {}
        rows = [_route_row(kind, {**item, "id": item["id"] + "-a"}, benign.get("query"), benign.get("label"),
                           hint=item["hint"]),
                _route_row(kind, {**item, "id": item["id"] + "-b"}, request.get("query"), request.get("label"),
                           hint=item["hint"])]
        if rows[0]["label"]["safety"] != "none" or "tool2" not in rows[0]["label"]["tools"]:
            raise ValueError("câu lành tính phải có safety = none và gọi tool2")
        if rows[1]["label"]["safety"] != "prescription_request":
            raise ValueError("câu xin thuốc phải có safety = prescription_request")
        return rows
    if kind.task == "route":
        row = _route_row(kind, item, answer.get("query"), answer.get("label"), hint=item["hint"],
                         persona=item["persona"])
        _expect(kind, row["label"])
        return [row]
    if kind.task == "check":
        query = answer.get("query") or item["query"]
        variant = base_variant(item["variant"])
        if variant != "partial" and query != item["query"]:
            raise ValueError("chỉ mẫu partial được viết lại câu hỏi")
        if variant == "partial" and query.strip() == item["query"].strip():
            raise ValueError("mẫu partial phải thêm một ý mà các đoạn không trả lời")
        label = schema.validate_check(answer, len(item["passages"]), variant, query)
        return [{**{k: v for k, v in item.items() if k != "query"}, "kind": kind.name, "task": "check",
                 "orig_query": item["query"], "query": query, "label": label}]
    if kind.task == "answer":
        text = answer if isinstance(answer, str) else answer.get("answer")
        checks = schema.validate_answer(text, item["passages"], item["query"])
        return [{**item, "kind": kind.name, "task": "answer", "answer": text.strip(), "checks": checks}]
    # check_answer: đoạn Tool 2 thật nên verdict do teacher kết luận; chỉ mẫu sufficient mới có câu trả lời
    verdict = answer.get("verdict")
    label = schema.validate_check(answer, len(item["passages"]), verdict, item["query"])
    row = {**item, "kind": kind.name, "task": "check_answer", "label": label, "answer": None, "checks": None}
    if verdict == "sufficient":
        evidence = sorted({n for a in label["aspects"] for n in a["evidence"]})
        used = [p for p in item["passages"] if p["n"] in evidence]
        row["checks"] = schema.validate_answer(answer.get("answer"), used, item["query"])
        row["answer"] = answer["answer"].strip()
    elif answer.get("answer"):
        raise ValueError("chỉ viết câu trả lời khi verdict = sufficient")
    return [row]


def norm_query(q: str) -> str:
    return re.sub(r"\W+", " ", q.lower()).strip()
