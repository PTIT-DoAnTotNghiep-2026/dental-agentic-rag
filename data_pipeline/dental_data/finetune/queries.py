"""Sinh câu hỏi cho fine-tune embedding, theo từng nhóm bệnh (mỗi nhóm một mô hình fine-tune riêng).

    python -m dental_data.finetune.queries select   --group all --parts 3   # kế hoạch: chunk nào, mấy câu hỏi
    python -m dental_data.finetune.queries heading  --group all             # câu hỏi có sẵn (heading tiếng Việt dạng hỏi)
    python -m dental_data.finetune.queries generate --group sau-rang --backend gemini --model <tên> --from 1 --to 500
    python -m dental_data.finetune.queries manual-export --group sau-rang --from 1 --to 500 --limit 25
    python -m dental_data.finetune.queries manual-import <file.json> --group sau-rang --generator <tên mô hình>
    python -m dental_data.finetune.queries status   --group all
    python -m dental_data.finetune.queries merge    --group all             # -> <nhóm>/queries_llm.jsonl

Đầu vào: chunk của nhóm, <data-dir>/<nhóm>/chunks.jsonl (mặc định data/chunk_data/<nhóm>/chunks.jsonl; nếu không có thì
<data-dir>/<nhóm>/processed/chunks.jsonl), hoặc một file chỉ định bằng --chunks.

Câu hỏi luôn là tiếng Việt; đoạn văn (positive) là tiếng Việt hoặc tiếng Anh. Mỗi nhóm nhắm `--target` cặp vi-vi và
`--target` cặp vi-en (mặc định 1500 + 1500), chọn dư BUFFER để bù chunk LLM bỏ qua. Mỗi chunk sinh MIN_Q câu; phía nào
thiếu chunk (thường là tiếng Việt) thì dùng hết chunk và tăng số câu mỗi chunk, tối đa MAX_Q. Chunk hai ngôn ngữ xếp xen
kẽ theo số câu hỏi tích lũy, nên mọi khoảng --from/--to hay --limit đều giữ tỉ lệ gần 1:1.

Đầu ra (mặc định data/finetune/):
    answers/<runner>__<generator>.jsonl   kết quả LLM theo chunk, dùng chung cho mọi nhóm
    manual/pending_<nhóm>_<runner>_<từ>-<đến>.jsonl
    <nhóm>/selection.jsonl  <nhóm>/queries_heading.jsonl  <nhóm>/queries_llm.jsonl

Đường dẫn (tham số dòng lệnh > biến môi trường / .env > mặc định):
    --data-dir FINETUNE_DATA_DIR  thư mục chứa <nhóm>/chunks.jsonl            (mặc định data/chunk_data/)
    --out-dir  FINETUNE_OUT_DIR   thư mục kết quả                            (mặc định data/finetune/)

Chạy nhiều lần, trên nhiều máy mà không trùng / mất:
- `select` đánh số 1..N cho các chunk cần sinh câu hỏi của một nhóm. Cùng một chunks.jsonl (và cùng --target) thì máy
  nào cũng ra cùng danh sách, nên các lần chạy dùng các khoảng `--from a --to b` (tính cả hai đầu) không giao nhau thì
  không trùng việc.
- Chunk đã có câu hỏi ở bất kỳ file nào trong answers/ thì bỏ qua, kể cả khi được sinh lúc chạy nhóm khác (một chunk có
  thể thuộc nhiều nhóm; câu hỏi chỉ phụ thuộc nội dung chunk).
- Mỗi runner (máy / lần chạy) ghi nối vào file riêng answers/<runner>__<generator>.jsonl, xong chunk nào flush ngay chunk đó.
- Gộp: chép answers/*.jsonl của mọi máy vào cùng thư mục answers/ rồi chạy `merge`; chunk có ở nhiều file chỉ giữ bản
  tạo sớm nhất. Mỗi bản ghi mang `corpus_version` của nhóm, merge cảnh báo nếu có bản ghi sinh từ chunks.jsonl khác.
"""
import argparse
import hashlib
import json
import math
import os
import socket
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..settings import DATA_DIR
from ..storage import append_jsonl, read_jsonl, setup_console, write_jsonl
from .llm import BACKENDS, Client, LLMError, generate, parse_questions

PROMPT_FILE = Path(__file__).parent / "prompts" / "query_generation.txt"

DISEASE_GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
STYLES = ["patient", "expert", "keyword"]  # câu thứ 4, 5 (nếu có) lặp lại patient, expert ở khía cạnh khác

TARGET = 1500            # số cặp (câu hỏi, đoạn văn) mỗi phía vi-vi / vi-en của một nhóm
BUFFER = 0.05            # chọn dư 5% để bù chunk LLM bỏ qua ([])
MIN_Q, MAX_Q = 3, 5      # số câu hỏi LLM mỗi chunk
MIN_CHARS = 200          # chunk ngắn hơn thường không đủ ý để hỏi
MAX_PROMPT_CHARS = 1500  # cắt đoạn văn đưa vào prompt, đủ để LLM nắm ý chính
BALANCE_WARN = 0.1       # merge cảnh báo khi số câu vi-vi và vi-en lệch nhau quá 10%


def style_of(i: int) -> str:
    return STYLES[i % len(STYLES)]


@dataclass
class Paths:
    data_dir: Path
    out_dir: Path
    chunks: Path | None = None  # file chunks.jsonl chỉ định thẳng (một nhóm)

    @classmethod
    def resolve(cls, data_dir: str | None = None, out_dir: str | None = None, chunks: str | None = None) -> "Paths":
        d = Path(data_dir or os.getenv("FINETUNE_DATA_DIR") or DATA_DIR / "chunk_data").expanduser().resolve()
        o = Path(out_dir or os.getenv("FINETUNE_OUT_DIR") or DATA_DIR / "finetune").expanduser().resolve()
        return cls(d, o, Path(chunks).expanduser().resolve() if chunks else None)

    def chunks_file(self, group: str) -> Path:
        """<data-dir>/<nhóm>/chunks.jsonl; nếu không có thì <data-dir>/<nhóm>/processed/chunks.jsonl (đầu ra của process)."""
        if self.chunks:
            return self.chunks
        flat = self.data_dir / group / "chunks.jsonl"
        processed = self.data_dir / group / "processed" / "chunks.jsonl"
        return processed if not flat.exists() and processed.exists() else flat

    def group_dir(self, group: str) -> Path:
        return self.out_dir / group

    @property
    def answers(self) -> Path:
        return self.out_dir / "answers"

    @property
    def manual(self) -> Path:
        return self.out_dir / "manual"


# ---------- chunk của một nhóm ----------

def load_chunks(paths: Paths, group: str) -> list[dict]:
    path = paths.chunks_file(group)
    if not path.exists():
        raise SystemExit(f"không thấy chunk của nhóm {group}: {path}\n  chỉ đường dẫn bằng --data-dir <thư mục chứa "
                         f"<nhóm>/chunks.jsonl>, --chunks <file chunks.jsonl> hoặc FINETUNE_DATA_DIR trong .env")
    return read_jsonl(path)


def corpus_version(chunks: list[dict]) -> str:
    """Dấu vân tay của chunks.jsonl (theo id và hash nội dung): hai máy cùng version thì số thứ tự chunk khớp nhau."""
    h = hashlib.sha1()
    for c in sorted(chunks, key=lambda c: c["id"]):
        h.update(f"{c['id']}\t{c.get('hash')}\n".encode("utf-8"))
    return h.hexdigest()[:8]


def _last_heading(heading: str) -> str:
    """Heading gộp dạng "A / B": lấy phần cuối, là mục gần nhất của đoạn văn."""
    return (heading or "").split(" / ")[-1].strip()


def heading_queries(paths: Paths, group: str) -> list[dict]:
    """Ghi <nhóm>/queries_heading.jsonl."""
    out = build_heading_queries(load_chunks(paths, group), group)
    path = paths.group_dir(group) / "queries_heading.jsonl"
    write_jsonl(path, out)
    print(f"heading [{group}]: {len(out)} câu hỏi vi-vi -> {path}")
    return out


def build_heading_queries(chunks: list[dict], group: str) -> list[dict]:
    """Câu hỏi có sẵn, không tốn LLM: heading tiếng Việt kết thúc bằng "?" (các mục hỏi đáp của tamanh, vinmec, ...)
    -> phần thân chunk (cặp vi-vi). Heading tiếng Anh không dùng, vì câu hỏi của bộ dữ liệu là tiếng Việt."""
    out = []
    by_heading: dict[tuple[str, str], dict] = {}
    for c in chunks:
        h = _last_heading(c["heading"])
        if c["lang"] != "vi" or not h.endswith("?") or c["chars"] < MIN_CHARS:
            continue
        # một mục hỏi đáp dài bị chia nhiều chunk: một câu hỏi, nhiều positive (`pos_ids`)
        q = by_heading.get((c["doc_id"], h))
        if q:
            q["pos_ids"].append(c["id"])
            continue
        q = {"query": h, "pos_id": c["id"], "pos_ids": [c["id"]], "method": "heading", "style": "heading",
             "query_lang": "vi", "lang_pair": "vi-vi", "group": group}
        by_heading[(c["doc_id"], h)] = q
        out.append(q)
    for i, q in enumerate(out):
        q["qid"] = f"{group}-h{i:05d}"
    return out


# ---------- kế hoạch: chunk nào, mấy câu hỏi (đánh số 1..N trong từng nhóm) ----------

def _hash(chunk_id: str) -> int:
    """Hash cố định theo id (không phụ thuộc thứ tự file, máy hay phiên bản Python)."""
    return int(hashlib.sha1(chunk_id.encode("utf-8")).hexdigest()[:12], 16)


def allocate(pool: list[dict], need: int) -> list[tuple[dict, int]]:
    """Chia `need` câu hỏi cho các chunk trong `pool` (đã xếp thứ tự): đủ chunk thì MIN_Q câu mỗi chunk, chỉ lấy số chunk
    cần; thiếu chunk thì dùng hết và tăng số câu mỗi chunk (chênh nhau tối đa 1), không quá MAX_Q."""
    if need <= 0 or not pool:
        return []
    if len(pool) * MIN_Q >= need:
        return [(c, MIN_Q) for c in pool[:math.ceil(need / MIN_Q)]]
    base, extra = divmod(need, len(pool))
    return [(c, min(base + (j < extra), MAX_Q)) for j, c in enumerate(pool)]


@dataclass
class Plan:
    items: list[tuple[int, dict, int]]  # (số thứ tự từ 1, chunk, số câu hỏi)
    heading: int                        # số câu hỏi heading (vi-vi, không tốn LLM)
    target: int

    def questions(self, lang: str) -> int:
        return sum(k for _, c, k in self.items if (c["lang"] == "vi") == (lang == "vi"))


def plan_group(chunks: list[dict], target: int = TARGET) -> Plan:
    """Kế hoạch sinh câu hỏi của một nhóm: `target` cặp vi-vi (trừ phần câu hỏi heading đã có) và `target` cặp vi-en,
    cộng BUFFER. Trong mỗi ngôn ngữ chunk xếp theo hash id (cùng chunks.jsonl thì máy nào cũng ra cùng kế hoạch). Hai
    ngôn ngữ xen kẽ theo số câu hỏi tích lũy: luôn lấy tiếp từ phía đang có ít câu hơn."""
    ok = sorted((c for c in chunks if (c["chars"] or 0) >= MIN_CHARS), key=lambda c: _hash(c["id"]))
    want = math.ceil(target * (1 + BUFFER))
    heading = len(build_heading_queries(chunks, ""))
    vi = allocate([c for c in ok if c["lang"] == "vi"], want - heading)
    en = allocate([c for c in ok if c["lang"] != "vi"], want)
    out, qv, qe, i, j = [], heading, 0, 0, 0
    while i < len(vi) or j < len(en):
        if j >= len(en) or (i < len(vi) and qv <= qe):
            out.append(vi[i])
            qv += vi[i][1]
            i += 1
        else:
            out.append(en[j])
            qe += en[j][1]
            j += 1
    return Plan([(n, c, k) for n, (c, k) in enumerate(out, 1)], heading, target)


def in_range(idx: int, start: int | None, end: int | None) -> bool:
    return (start is None or idx >= start) and (end is None or idx <= end)


def select(paths: Paths, group: str, args):
    chunks = load_chunks(paths, group)
    plan = plan_group(chunks, args.target)
    path = paths.group_dir(group) / "selection.jsonl"
    write_jsonl(path, [{"idx": i, "chunk_id": c["id"], "lang": c["lang"], "n_questions": k, "source": c["source"]}
                       for i, c, k in plan.items])
    langs = Counter(c["lang"] for _, c, _ in plan.items)
    qv, qe = plan.questions("vi"), plan.questions("en")
    print(f"select [{group}]: {len(plan.items)} chunk (vi {langs['vi']}, en {langs['en']}), dự kiến vi-vi "
          f"{qv + plan.heading} (LLM {qv} + heading {plan.heading}), vi-en {qe}; corpus_version "
          f"{corpus_version(chunks)} -> {path}")
    for side, n in (("vi-vi", qv + plan.heading), ("vi-en", qe)):
        if n < plan.target:
            print(f"  ! {side}: nhóm không đủ chunk cho {plan.target} câu hỏi (tối đa {MAX_Q} câu mỗi chunk)")
    if args.parts:
        size = -(-len(plan.items) // args.parts)
        for m in range(args.parts):
            a, b = m * size + 1, min((m + 1) * size, len(plan.items))
            if a <= b:
                print(f"  phần {m + 1}: --from {a} --to {b}")


# ---------- kết quả: answers/<runner>__<generator>.jsonl (chung mọi nhóm) ----------

def _slug(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-." else "-" for ch in s).strip("-").lower() or "x"


def default_runner() -> str:
    return os.getenv("FINETUNE_RUNNER") or socket.gethostname()


def answer_file(paths: Paths, runner: str, generator: str) -> Path:
    return paths.answers / f"{_slug(runner)}__{_slug(generator)}.jsonl"


def load_answers(paths: Paths) -> list[dict]:
    out = []
    for f in sorted(paths.answers.glob("*.jsonl")):
        for r in read_jsonl(f):
            out.append(r | {"_file": f.name})
    return out


def done_ids(paths: Paths) -> set[str]:
    return {r["chunk_id"] for r in load_answers(paths)}


def prompt_version() -> str:
    """Hash của file prompt: đổi prompt thì câu hỏi mới mang phiên bản khác, so sánh / báo cáo được."""
    return hashlib.sha1(PROMPT_FILE.read_bytes()).hexdigest()[:8]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record(chunk: dict, group: str, idx: int | None, questions: list[str], generator: str, backend: str,
            runner: str, version: str) -> dict:
    return {"chunk_id": chunk["id"], "group": group, "idx": idx, "chunk_hash": chunk.get("hash"),
            "questions": questions, "generator": generator, "backend": backend, "prompt_version": prompt_version(),
            "corpus_version": version, "runner": runner, "created_at": _now()}


def _body(c: dict) -> str:
    """Bỏ heading khỏi đoạn văn đưa cho LLM (tránh câu hỏi chỉ chép lại heading), cắt bớt nếu quá dài."""
    text = c["text"] or ""
    h = _last_heading(c["heading"])
    if h and text.startswith(h):
        text = text[len(h):].lstrip()
    if len(text) > MAX_PROMPT_CHARS:
        text = text[:MAX_PROMPT_CHARS].rsplit(" ", 1)[0] + " …"
    return text


def build_prompt(template: str, c: dict, n: int) -> str:
    # replace thay vì str.format: mẫu JSON trong prompt có dấu ngoặc nhọn
    return (template.replace("{n}", str(n)).replace("{title}", c["title"] or "")
            .replace("{heading}", c["heading"] or "").replace("{text}", _body(c)))


def pending_chunks(paths: Paths, plan: Plan, args, exclude: set[str] = frozenset()) -> list[tuple[int, dict, int]]:
    """Chunk trong khoảng --from..--to chưa có câu hỏi, theo thứ tự, tối đa --limit."""
    done = done_ids(paths) | set(exclude)
    todo = [(i, c, k) for i, c, k in plan.items if in_range(i, args.start, args.end) and c["id"] not in done]
    return todo[:args.limit] if args.limit else todo


def _range_label(group: str, args) -> str:
    return f"[{group}] chunk {args.start or 1}..{args.end or 'cuối'}"


# ---------- sinh bằng API / mô hình local ----------

def run_generate(paths: Paths, args):
    client = Client(args.backend, args.model, base_url=args.base_url, temperature=args.temperature)
    generator = args.generator or args.model
    runner = args.runner or default_runner()
    chunks = load_chunks(paths, args.group)
    version = corpus_version(chunks)
    todo = pending_chunks(paths, plan_group(chunks, args.target), args)
    out_path = answer_file(paths, runner, generator)
    template = PROMPT_FILE.read_text(encoding="utf-8")
    print(f"generate {_range_label(args.group, args)}: {len(todo)} chunk chưa có câu hỏi "
          f"({sum(k for *_, k in todo)} câu dự kiến), {args.backend}/{args.model}, {args.workers} luồng -> {out_path}")
    ok = skipped = failed = 0
    started = time.time()
    with append_jsonl(out_path) as write, ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(generate, client, build_prompt(template, c, k), k): (i, c) for i, c, k in todo}
        try:
            for n, fut in enumerate(as_completed(futures), 1):
                i, c = futures[fut]
                try:
                    qs = fut.result()
                except LLMError as e:  # không ghi gì, lần chạy sau thử lại chunk này
                    failed += 1
                    print(f"  ! #{i} {c['id']}: {e}")
                    continue
                write(_record(c, args.group, i, qs, generator, args.backend, runner, version))
                ok += bool(qs)
                skipped += not qs
                if n % 20 == 0 or n == len(todo):
                    print(f"  {n}/{len(todo)} ({time.time() - started:.0f}s)")
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            print("  dừng; chunk đã xong vẫn được lưu, chạy lại lệnh để làm tiếp")
    print(f"xong: {ok} chunk có câu hỏi, {skipped} chunk bỏ qua, {failed} lỗi (chạy lại để thử tiếp)")


# ---------- sinh thủ công (LLM trong giao diện chat) ----------

def _open_manual_ids(paths: Paths) -> set[str]:
    """Chunk đang nằm trong file pending chưa nhập: không xuất lại cho lần sau."""
    ids = set()
    for f in paths.manual.glob("pending_*.jsonl"):
        ids |= {r["id"] for r in read_jsonl(f)}
    return ids - done_ids(paths)


def manual_export(paths: Paths, args):
    runner = args.runner or default_runner()
    plan = plan_group(load_chunks(paths, args.group), args.target)
    todo = pending_chunks(paths, plan, args, exclude=_open_manual_ids(paths))
    if not todo:
        print(f"không còn chunk nào cần sinh câu hỏi {_range_label(args.group, args)}")
        return
    stem = f"pending_{args.group}_{_slug(runner)}_{todo[0][0]:05d}-{todo[-1][0]:05d}"
    path, n = paths.manual / f"{stem}.jsonl", 1
    while path.exists():  # không ghi đè file pending cũ
        n += 1
        path = paths.manual / f"{stem}-{n}.jsonl"
    write_jsonl(path, [{"idx": i, "id": c["id"], "n_questions": k, "lang": c["lang"], "title": c["title"],
                        "heading": c["heading"], "text": _body(c)} for i, c, k in todo])
    print(f"manual-export {_range_label(args.group, args)}: {len(todo)} chunk (#{todo[0][0]}..#{todo[-1][0]}) "
          f"-> {path}")
    print("  hướng dẫn: dental_data/finetune/prompts/query_generation.md")


def manual_import(paths: Paths, args):
    runner = args.runner or default_runner()
    chunks = load_chunks(paths, args.group)
    by_id = {c["id"]: c for c in chunks}
    planned = {c["id"]: (i, k) for i, c, k in plan_group(chunks, args.target).items}
    version = corpus_version(chunks)
    answers = json.loads(Path(args.file).read_text(encoding="utf-8"))
    done = done_ids(paths)
    ok = dup = bad = 0
    with append_jsonl(answer_file(paths, runner, args.generator)) as write:
        for cid, qs in answers.items():
            if cid not in by_id:
                bad += 1
                print(f"  ! id không có trong nhóm {args.group}: {cid}")
                continue
            if cid in done:
                dup += 1
                continue
            idx, k = planned.get(cid, (None, None))
            try:  # chunk ngoài kế hoạch: chấp nhận MIN_Q..MAX_Q câu
                n = k or min(max(len(qs) if isinstance(qs, list) else 0, MIN_Q), MAX_Q)
                qs = parse_questions(json.dumps(qs, ensure_ascii=False), n)
            except LLMError as e:
                bad += 1
                print(f"  ! {cid}: {e}")
                continue
            write(_record(by_id[cid], args.group, idx, qs, args.generator, "manual", runner, version))
            done.add(cid)
            ok += 1
    print(f"manual-import [{args.group}]: {ok} chunk mới, {dup} chunk đã có (bỏ qua), {bad} lỗi")


# ---------- tiến độ và gộp ----------

def _dedupe(answers: list[dict]) -> tuple[dict[str, dict], int]:
    """Mỗi chunk giữ một bản: bản tạo sớm nhất (cùng thời điểm thì theo tên file), nên gộp ở máy nào cũng ra một kết
    quả."""
    best: dict[str, dict] = {}
    for r in sorted(answers, key=lambda r: (r["created_at"], r["_file"])):
        best.setdefault(r["chunk_id"], r)
    return best, len(answers) - len(best)


def status(paths: Paths, group: str, args):
    chunks = load_chunks(paths, group)
    items = [(i, c, k) for i, c, k in plan_group(chunks, args.target).items if in_range(i, args.start, args.end)]
    best, _ = _dedupe(load_answers(paths))
    by_lang = Counter(c["lang"] for _, c, _ in items)
    done_lang = Counter(c["lang"] for _, c, _ in items if c["id"] in best)
    got = Counter(c["lang"] for _, c, _ in items if c["id"] in best for _ in best[c["id"]]["questions"])
    want = Counter({lang: sum(k for _, c, k in items if c["lang"] == lang) for lang in by_lang})
    reused = sum(1 for _, c, _ in items if c["id"] in best and best[c["id"]].get("group") not in (None, group))
    todo = [i for i, c, _ in items if c["id"] not in best]
    print(f"{_range_label(group, args)} (corpus_version {corpus_version(chunks)}): "
          f"xong {sum(done_lang.values())}/{len(items)} chunk "
          f"({', '.join(f'{lang} {done_lang[lang]}/{n}' for lang, n in by_lang.items())}); câu hỏi LLM "
          + ", ".join(f"vi-{lang} {got[lang]}/{want[lang]}" for lang in by_lang)
          + (f"; {reused} chunk dùng lại từ nhóm khác" if reused else "")
          + (f"; chunk đầu tiên chưa có câu hỏi: #{todo[0]}" if todo else ""))


def report_balance(paths: Paths, group: str, llm_queries: list[dict], target: int):
    """Số câu vi-vi (LLM + heading) và vi-en so với mục tiêu. Lệch do LLM bỏ qua chunk ([]) ở một ngôn ngữ nhiều hơn:
    cân lại khi tạo triplet (lấy mẫu), hoặc tăng --target rồi sinh thêm."""
    llm = Counter(q["lang_pair"] for q in llm_queries)
    heading = len(read_jsonl(paths.group_dir(group) / "queries_heading.jsonl"))
    vi, en = llm["vi-vi"] + heading, llm["vi-en"]
    print(f"  cân bằng: vi-vi {vi}/{target} (LLM {llm['vi-vi']} + heading {heading}), vi-en {en}/{target}")
    if vi and en and abs(vi - en) / max(vi, en) > BALANCE_WARN:
        print(f"  ! vi-vi và vi-en lệch {abs(vi - en) / max(vi, en):.0%}")


def merge(paths: Paths, group: str, target: int = TARGET) -> list[dict]:
    """<nhóm>/queries_llm.jsonl: câu hỏi của mọi chunk trong nhóm đã có kết quả (kể cả chunk ngoài kế hoạch, ví dụ
    được sinh khi chạy nhóm khác)."""
    chunks = load_chunks(paths, group)
    version = corpus_version(chunks)
    best, _ = _dedupe(load_answers(paths))
    out, skipped, changed, other = [], 0, 0, Counter()
    for c in sorted(chunks, key=lambda c: c["id"]):
        r = best.get(c["id"])
        if r is None:
            continue
        changed += r.get("chunk_hash") not in (None, c.get("hash"))
        if r.get("group") == group and r.get("corpus_version") not in (None, version):
            other[r["corpus_version"]] += 1
        if not r["questions"]:
            skipped += 1
            continue
        for n, q in enumerate(r["questions"]):
            out.append({"query": q, "pos_id": c["id"], "pos_ids": [c["id"]], "method": "llm", "style": style_of(n),
                        "query_lang": "vi", "lang_pair": f"vi-{c['lang']}", "group": group,
                        "generator": r["generator"], "backend": r["backend"],
                        "prompt_version": r["prompt_version"], "runner": r["runner"]})
    for i, q in enumerate(out):
        q["qid"] = f"{group}-l{i:05d}"
    path = paths.group_dir(group) / "queries_llm.jsonl"
    write_jsonl(path, out)
    print(f"merge [{group}]: {len(out)} câu hỏi, {skipped} chunk bỏ qua ([]) -> {path}")
    if out:
        print(f"  generator: {dict(Counter(q['generator'] for q in out))}")
    report_balance(paths, group, out, target)
    if changed:
        print(f"  ! {changed} chunk đã đổi nội dung từ lúc sinh câu hỏi")
    if other:
        print(f"  ! {sum(other.values())} chunk sinh từ chunks.jsonl khác (version {', '.join(other)}, "
              f"hiện tại {version})")
    return out


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.queries")
    p.add_argument("--data-dir", help="thư mục chứa <nhóm>/chunks.jsonl (mặc định: $FINETUNE_DATA_DIR "
                                      "hoặc data/chunk_data/)")
    p.add_argument("--chunks", help="file chunks.jsonl của nhóm đang chạy, thay cho --data-dir (chỉ với một nhóm)")
    p.add_argument("--out-dir", help="thư mục kết quả (mặc định: $FINETUNE_OUT_DIR hoặc data/finetune/)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def group_arg(sp, allow_all):
        sp.add_argument("--group", required=True, choices=DISEASE_GROUPS + (["all"] if allow_all else []),
                        help="nhóm bệnh" + (" (all: mọi nhóm)" if allow_all else ""))

    def target_arg(sp):
        sp.add_argument("--target", type=int, default=TARGET,
                        help=f"số cặp mỗi phía vi-vi / vi-en của một nhóm (mặc định {TARGET})")

    def selection_args(sp, work=True):
        sp.add_argument("--from", dest="start", type=int, help="số thứ tự chunk bắt đầu (từ 1, xem selection.jsonl)")
        sp.add_argument("--to", dest="end", type=int, help="số thứ tự chunk kết thúc (tính cả chunk này)")
        target_arg(sp)
        if work:
            sp.add_argument("--limit", type=int, help="số chunk tối đa lần này (mặc định: hết khoảng)")
            sp.add_argument("--runner", help="tên runner ghi vào kết quả (mặc định: $FINETUNE_RUNNER hoặc tên máy)")

    s = sub.add_parser("select", help="ghi <nhóm>/selection.jsonl (chunk, số câu hỏi) và gợi ý chia khoảng")
    group_arg(s, True)
    s.add_argument("--parts", type=int, help="gợi ý chia đều thành N khoảng")
    target_arg(s)
    group_arg(sub.add_parser("heading", help="câu hỏi có sẵn từ heading tiếng Việt dạng hỏi"), True)

    g = sub.add_parser("generate", help="sinh bằng API ngoài hoặc mô hình local")
    group_arg(g, False)
    g.add_argument("--backend", required=True, choices=list(BACKENDS))
    g.add_argument("--model", required=True)
    g.add_argument("--base-url", help="server tương thích OpenAI (LM Studio, vLLM, OpenRouter, ...)")
    g.add_argument("--generator", help="tên ghi vào kết quả (mặc định: --model)")
    g.add_argument("--workers", type=int, default=4, help="số request song song (local: nên để 1)")
    g.add_argument("--temperature", type=float, default=0.7)
    selection_args(g)

    me = sub.add_parser("manual-export", help="xuất chunk để sinh bằng LLM trong giao diện chat")
    group_arg(me, False)
    selection_args(me)
    mi = sub.add_parser("manual-import", help="nhập câu hỏi sinh thủ công")
    mi.add_argument("file")
    group_arg(mi, False)
    mi.add_argument("--generator", required=True, help="tên mô hình đã dùng, ví dụ claude-opus-5-5")
    mi.add_argument("--runner")
    target_arg(mi)

    st = sub.add_parser("status", help="tiến độ trong khoảng --from..--to")
    group_arg(st, True)
    selection_args(st, work=False)
    mg = sub.add_parser("merge", help="gộp answers/*.jsonl -> <nhóm>/queries_llm.jsonl")
    group_arg(mg, True)
    target_arg(mg)

    args = p.parse_args()
    groups = DISEASE_GROUPS if args.group == "all" else [args.group]
    if args.chunks and len(groups) > 1:
        raise SystemExit("--chunks chỉ dùng với một nhóm (--group <nhóm>)")
    paths = Paths.resolve(args.data_dir, args.out_dir, args.chunks)

    single = {"generate": run_generate, "manual-export": manual_export, "manual-import": manual_import}
    per_group = {"select": lambda g: select(paths, g, args), "heading": lambda g: heading_queries(paths, g),
                 "status": lambda g: status(paths, g, args), "merge": lambda g: merge(paths, g, args.target)}
    if args.cmd in single:
        single[args.cmd](paths, args)
        return
    for group in groups:
        per_group[args.cmd](group)
    if args.cmd in ("status", "merge"):
        _, dups = _dedupe(load_answers(paths))
        if dups:
            print(f"! {dups} bản trùng (cùng chunk ở nhiều file trong answers/) - chỉ giữ bản tạo sớm nhất")


if __name__ == "__main__":
    main()
