"""Sinh câu hỏi cho fine-tune embedding từ một file corpus.jsonl dùng chung.

    python -m dental_data.finetune.queries corpus     # gộp chunk 5 nhóm bệnh -> corpus.jsonl, dùng chung cho mọi máy
    python -m dental_data.finetune.queries select --parts 3     # danh sách chunk cần sinh câu hỏi + gợi ý chia khoảng
    python -m dental_data.finetune.queries generate --backend gemini --model <tên> --from 1 --to 2000 [--limit 200]
    python -m dental_data.finetune.queries manual-export --from 1 --to 2000 --limit 25   # LLM trong giao diện chat
    python -m dental_data.finetune.queries manual-import <file.json> --generator <tên mô hình>
    python -m dental_data.finetune.queries status [--from 1 --to 2000]
    python -m dental_data.finetune.queries merge      # gộp mọi file trong answers/ -> queries_llm.jsonl
    python -m dental_data.finetune.queries heading    # câu hỏi có sẵn từ heading dạng câu hỏi + tiêu đề EuropePMC

Đường dẫn (tham số dòng lệnh > biến môi trường / .env > mặc định):
    --corpus   FINETUNE_CORPUS    file corpus.jsonl dùng chung        (mặc định data/finetune/corpus.jsonl)
    --out-dir  FINETUNE_OUT_DIR   thư mục chứa answers/, manual/, ... (mặc định: thư mục chứa file corpus)

Chạy nhiều lần, trên nhiều máy mà không trùng / mất:
- `select` đánh số 1..N cho các chunk cần sinh câu hỏi. Cùng một corpus.jsonl thì máy nào cũng ra cùng danh sách, nên
  các lần chạy dùng các khoảng `--from a --to b` (tính cả hai đầu) không giao nhau thì không bao giờ trùng việc.
- Chunk đã có câu hỏi ở bất kỳ file nào trong answers/ thì bỏ qua; mỗi ngày chạy `--limit` một ít là làm tiếp phần còn lại.
- Mỗi runner (máy / lần chạy) ghi nối vào file riêng answers/<runner>__<generator>.jsonl, xong chunk nào flush ngay chunk đó.
- Gộp: chép answers/*.jsonl của mọi máy vào cùng thư mục answers/ rồi chạy `merge`; chunk có ở nhiều file chỉ giữ bản
  tạo sớm nhất. Mỗi bản ghi mang `corpus_version`, merge cảnh báo nếu có bản ghi sinh từ corpus khác.
"""
import argparse
import hashlib
import json
import os
import socket
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..settings import DATA_DIR
from ..storage import append_jsonl, read_jsonl, setup_console, write_jsonl
from .llm import BACKENDS, Client, LLMError, generate, parse_questions

DEFAULT_CORPUS = DATA_DIR / "finetune" / "corpus.jsonl"
PROMPT_FILE = Path(__file__).parent / "prompts" / "query_generation.txt"

DISEASE_GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
STYLES = ["patient", "expert", "keyword"]
CORPUS_FIELDS = ("id", "doc_id", "hash", "lang", "source", "url", "title", "heading", "text", "passage", "chars")

MIN_CHARS = 200          # chunk ngắn hơn thường không đủ ý để hỏi
MAX_PROMPT_CHARS = 1500  # cắt đoạn văn đưa vào prompt, đủ để LLM nắm ý chính
EN_PER_GROUP = 800       # số chunk tiếng Anh mỗi nhóm bệnh; tiếng Việt lấy hết


@dataclass
class Paths:
    corpus: Path
    out_dir: Path

    @classmethod
    def resolve(cls, corpus: str | None = None, out_dir: str | None = None) -> "Paths":
        c = Path(corpus or os.getenv("FINETUNE_CORPUS") or DEFAULT_CORPUS).expanduser().resolve()
        o = Path(out_dir or os.getenv("FINETUNE_OUT_DIR") or c.parent).expanduser().resolve()
        return cls(c, o)

    @property
    def answers(self) -> Path:
        return self.out_dir / "answers"

    @property
    def manual(self) -> Path:
        return self.out_dir / "manual"

    @property
    def selection(self) -> Path:
        return self.out_dir / "selection.jsonl"

    @property
    def llm_queries(self) -> Path:
        return self.out_dir / "queries_llm.jsonl"

    @property
    def heading_queries(self) -> Path:
        return self.out_dir / "queries_heading.jsonl"


# ---------- corpus và câu hỏi có sẵn ----------

def build_corpus(paths: Paths, data_dir: Path = DATA_DIR) -> list[dict]:
    """Gộp chunk của 5 nhóm bệnh; một chunk có thể nằm ở nhiều nhóm nên gom lại thành `disease_groups`."""
    corpus: dict[str, dict] = {}
    for group in DISEASE_GROUPS:
        for c in read_jsonl(data_dir / group / "processed" / "chunks.jsonl"):
            rec = corpus.setdefault(c["id"], {k: c.get(k) for k in CORPUS_FIELDS} | {"disease_groups": []})
            if group not in rec["disease_groups"]:
                rec["disease_groups"].append(group)
    records = sorted(corpus.values(), key=lambda r: r["id"])
    if not records:
        raise SystemExit(f"không có chunk nào trong {data_dir}/<nhóm bệnh>/processed/chunks.jsonl")
    write_jsonl(paths.corpus, records)
    print(f"corpus: {len(records)} chunk ({dict(Counter(r['lang'] for r in records))}), "
          f"corpus_version {corpus_version(records)} -> {paths.corpus}")
    return records


def load_corpus(paths: Paths) -> list[dict]:
    if not paths.corpus.exists():
        raise SystemExit(f"không thấy corpus: {paths.corpus}\n  chỉ đường dẫn bằng --corpus <file> hoặc "
                         f"FINETUNE_CORPUS trong .env (hoặc tạo bằng lệnh `corpus` nếu có dữ liệu đã process)")
    return read_jsonl(paths.corpus)


def corpus_version(corpus: list[dict]) -> str:
    """Dấu vân tay của corpus (theo danh sách id và nội dung): hai máy cùng version thì số thứ tự chunk khớp nhau."""
    h = hashlib.sha1()
    for c in sorted(corpus, key=lambda c: c["id"]):
        h.update(f"{c['id']}\t{c.get('hash')}\n".encode("utf-8"))
    return h.hexdigest()[:8]


def _last_heading(heading: str) -> str:
    """Heading gộp dạng "A / B": lấy phần cuối, là mục gần nhất của đoạn văn."""
    return (heading or "").split(" / ")[-1].strip()


def heading_queries(paths: Paths) -> list[dict]:
    """Câu hỏi có sẵn, không tốn LLM:
    - heading kết thúc bằng "?" (các mục hỏi đáp của tamanh, vinmec, nidcr, ...): heading -> phần thân chunk;
    - EuropePMC: tiêu đề bài báo -> chunk abstract đầu tiên (cặp title -> abstract)."""
    out = []
    by_heading: dict[tuple[str, str], dict] = {}
    first_abstract: dict[str, dict] = {}
    for c in load_corpus(paths):
        h = _last_heading(c["heading"])
        if h.endswith("?") and c["chars"] >= MIN_CHARS:
            # một mục hỏi đáp dài bị chia nhiều chunk: một câu hỏi, nhiều positive (`pos_ids`)
            q = by_heading.get((c["doc_id"], h))
            if q:
                q["pos_ids"].append(c["id"])
                continue
            lang = "vi" if c["lang"] == "vi" else "en"
            q = {"query": h, "pos_id": c["id"], "pos_ids": [c["id"]], "method": "heading", "style": "heading",
                 "query_lang": lang, "lang_pair": f"{lang}-{c['lang']}", "disease_groups": c["disease_groups"]}
            by_heading[(c["doc_id"], h)] = q
            out.append(q)
        if c["source"] == "europepmc" and c["heading"] == "Abstract":
            prev = first_abstract.get(c["doc_id"])
            if prev is None or c["id"] < prev["id"]:
                first_abstract[c["doc_id"]] = c
    for c in first_abstract.values():
        if c["title"] and c["chars"] >= MIN_CHARS:
            out.append({"query": c["title"], "pos_id": c["id"], "pos_ids": [c["id"]], "method": "title",
                        "style": "title", "query_lang": "en", "lang_pair": "en-en",
                        "disease_groups": c["disease_groups"]})
    for i, q in enumerate(out):
        q["qid"] = f"h{i:05d}"
    write_jsonl(paths.heading_queries, out)
    print(f"heading: {len(out)} câu hỏi ({dict(Counter(q['method'] for q in out))}) -> {paths.heading_queries}")
    return out


# ---------- danh sách chunk cần sinh câu hỏi (đánh số 1..N) ----------

def _hash(chunk_id: str) -> int:
    """Hash cố định theo id (không phụ thuộc thứ tự corpus, máy hay phiên bản Python)."""
    return int(hashlib.sha1(chunk_id.encode("utf-8")).hexdigest()[:12], 16)


def select_chunks(corpus: list[dict], en_per_group: int = EN_PER_GROUP) -> list[dict]:
    """Chunk cần sinh câu hỏi: toàn bộ tiếng Việt + `en_per_group` chunk tiếng Anh mỗi nhóm bệnh (nhóm đầu tiên của
    chunk), để EuropePMC không lấn át phần tiếng Việt. Mẫu tiếng Anh chọn theo hash id, nên cùng corpus thì ai chạy cũng
    ra cùng danh sách. Thứ tự: tiếng Việt trước, sau đó tiếng Anh xen kẽ các nhóm bệnh."""
    ok = [c for c in corpus if (c["chars"] or 0) >= MIN_CHARS]
    vi = sorted((c for c in ok if c["lang"] == "vi"), key=lambda c: _hash(c["id"]))
    en_by_group = defaultdict(list)
    for c in ok:
        if c["lang"] != "vi":
            en_by_group[c["disease_groups"][0]].append(c)
    picked = [sorted(en_by_group[g], key=lambda c: _hash(c["id"]))[:en_per_group] for g in DISEASE_GROUPS]
    en = [c for row in zip(*[p + [None] * (en_per_group - len(p)) for p in picked]) for c in row if c]
    return vi + en


def numbered(corpus: list[dict], en_per_group: int) -> list[tuple[int, dict]]:
    """(số thứ tự từ 1, chunk), khớp với cột `idx` của selection.jsonl."""
    return list(enumerate(select_chunks(corpus, en_per_group), 1))


def in_range(idx: int, start: int | None, end: int | None) -> bool:
    return (start is None or idx >= start) and (end is None or idx <= end)


def select(paths: Paths, args):
    corpus = load_corpus(paths)
    items = numbered(corpus, args.en_per_group)
    version = corpus_version(corpus)
    write_jsonl(paths.selection, [{"idx": i, "chunk_id": c["id"], "lang": c["lang"],
                                   "disease_group": c["disease_groups"][0], "source": c["source"]} for i, c in items])
    n_vi = sum(c["lang"] == "vi" for _, c in items)
    print(f"select: {len(items)} chunk (vi: 1-{n_vi}, en: {n_vi + 1}-{len(items)}), "
          f"corpus_version {version} -> {paths.selection}")
    if args.parts:
        size = -(-len(items) // args.parts)
        for m in range(args.parts):
            a, b = m * size + 1, min((m + 1) * size, len(items))
            print(f"  phần {m + 1}: --from {a} --to {b}")


# ---------- kết quả: answers/<runner>__<generator>.jsonl ----------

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


def _record(chunk: dict, idx: int | None, questions: list[str], generator: str, backend: str, runner: str,
            version: str) -> dict:
    return {"chunk_id": chunk["id"], "idx": idx, "chunk_hash": chunk.get("hash"), "questions": questions,
            "generator": generator, "backend": backend, "prompt_version": prompt_version(),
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


def build_prompt(template: str, c: dict) -> str:
    # replace thay vì str.format: mẫu JSON trong prompt có dấu ngoặc nhọn
    return (template.replace("{title}", c["title"] or "").replace("{heading}", c["heading"] or "")
            .replace("{text}", _body(c)))


def pending_chunks(paths: Paths, corpus: list[dict], args, exclude: set[str] = frozenset()) -> list[tuple[int, dict]]:
    """Chunk trong khoảng --from..--to chưa có câu hỏi, theo thứ tự, tối đa --limit."""
    done = done_ids(paths) | set(exclude)
    todo = [(i, c) for i, c in numbered(corpus, args.en_per_group)
            if in_range(i, args.start, args.end) and c["id"] not in done]
    return todo[:args.limit] if args.limit else todo


def _range_label(args) -> str:
    return f"chunk {args.start or 1}..{args.end or 'cuối'}"


# ---------- sinh bằng API / mô hình local ----------

def run_generate(paths: Paths, args):
    client = Client(args.backend, args.model, base_url=args.base_url, temperature=args.temperature)
    generator = args.generator or args.model
    runner = args.runner or default_runner()
    corpus = load_corpus(paths)
    version = corpus_version(corpus)
    todo = pending_chunks(paths, corpus, args)
    out_path = answer_file(paths, runner, generator)
    template = PROMPT_FILE.read_text(encoding="utf-8")
    print(f"generate: {len(todo)} chunk chưa có câu hỏi ({_range_label(args)}), {args.backend}/{args.model}, "
          f"{args.workers} luồng -> {out_path}")
    ok = skipped = failed = 0
    started = time.time()
    with append_jsonl(out_path) as write, ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(generate, client, build_prompt(template, c), len(STYLES)): (i, c) for i, c in todo}
        try:
            for n, fut in enumerate(as_completed(futures), 1):
                i, c = futures[fut]
                try:
                    qs = fut.result()
                except LLMError as e:  # không ghi gì, lần chạy sau thử lại chunk này
                    failed += 1
                    print(f"  ! #{i} {c['id']}: {e}")
                    continue
                write(_record(c, i, qs, generator, args.backend, runner, version))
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
    todo = pending_chunks(paths, load_corpus(paths), args, exclude=_open_manual_ids(paths))
    if not todo:
        print(f"không còn chunk nào cần sinh câu hỏi ({_range_label(args)})")
        return
    stem = f"pending_{_slug(runner)}_{todo[0][0]:05d}-{todo[-1][0]:05d}"
    path, n = paths.manual / f"{stem}.jsonl", 1
    while path.exists():  # không ghi đè file pending cũ
        n += 1
        path = paths.manual / f"{stem}-{n}.jsonl"
    write_jsonl(path, [{"idx": i, "id": c["id"], "lang": c["lang"], "title": c["title"], "heading": c["heading"],
                        "text": _body(c)} for i, c in todo])
    print(f"manual-export: {len(todo)} chunk (#{todo[0][0]}..#{todo[-1][0]}) -> {path}")
    print("  hướng dẫn: dental_data/finetune/prompts/query_generation.md")


def manual_import(paths: Paths, args):
    runner = args.runner or default_runner()
    corpus = load_corpus(paths)
    by_id = {c["id"]: c for c in corpus}
    idx = {c["id"]: i for i, c in numbered(corpus, EN_PER_GROUP)}
    version = corpus_version(corpus)
    answers = json.loads(Path(args.file).read_text(encoding="utf-8"))
    done = done_ids(paths)
    ok = dup = bad = 0
    with append_jsonl(answer_file(paths, runner, args.generator)) as write:
        for cid, qs in answers.items():
            if cid not in by_id:
                bad += 1
                print(f"  ! id không có trong corpus: {cid}")
                continue
            if cid in done:
                dup += 1
                continue
            try:
                qs = parse_questions(json.dumps(qs, ensure_ascii=False), len(STYLES))
            except LLMError as e:
                bad += 1
                print(f"  ! {cid}: {e}")
                continue
            write(_record(by_id[cid], idx.get(cid), qs, args.generator, "manual", runner, version))
            done.add(cid)
            ok += 1
    print(f"manual-import: {ok} chunk mới, {dup} chunk đã có (bỏ qua), {bad} lỗi")


# ---------- tiến độ và gộp ----------

def _dedupe(answers: list[dict]) -> tuple[list[dict], int]:
    """Mỗi chunk giữ một bản: bản tạo sớm nhất (cùng thời điểm thì theo tên file), nên gộp ở máy nào cũng ra một kết
    quả."""
    best: dict[str, dict] = {}
    for r in sorted(answers, key=lambda r: (r["created_at"], r["_file"])):
        best.setdefault(r["chunk_id"], r)
    return list(best.values()), len(answers) - len(best)


def status(paths: Paths, args):
    corpus = load_corpus(paths)
    items = [(i, c) for i, c in numbered(corpus, args.en_per_group) if in_range(i, args.start, args.end)]
    answers, dups = _dedupe(load_answers(paths))
    done = {r["chunk_id"] for r in answers}
    by_lang = Counter(c["lang"] for _, c in items)
    done_lang = Counter(c["lang"] for _, c in items if c["id"] in done)
    todo = [i for i, c in items if c["id"] not in done]
    print(f"corpus {paths.corpus} (corpus_version {corpus_version(corpus)})")
    print(f"{_range_label(args)}: xong {sum(done_lang.values())}/{len(items)} "
          f"({', '.join(f'{lang} {done_lang[lang]}/{n}' for lang, n in by_lang.items())})"
          + (f"; chunk đầu tiên chưa có câu hỏi: #{todo[0]}" if todo else ""))
    for (runner, gen), n in sorted(Counter((r["runner"], r["generator"]) for r in answers).items()):
        print(f"  {runner} / {gen}: {n}")
    if dups:
        print(f"  {dups} bản trùng (cùng chunk ở nhiều file) - merge chỉ giữ bản sớm nhất")


def merge(paths: Paths, args=None):
    corpus = load_corpus(paths)
    by_id = {c["id"]: c for c in corpus}
    version = corpus_version(corpus)
    answers, dups = _dedupe(load_answers(paths))
    out, skipped, missing, changed = [], 0, 0, 0
    for r in sorted(answers, key=lambda r: r["chunk_id"]):
        c = by_id.get(r["chunk_id"])
        if c is None:  # corpus process lại, chunk không còn
            missing += 1
            continue
        changed += r.get("chunk_hash") not in (None, c.get("hash"))
        if not r["questions"]:
            skipped += 1
            continue
        for style, q in zip(STYLES, r["questions"]):
            out.append({"query": q, "pos_id": c["id"], "pos_ids": [c["id"]], "method": "llm", "style": style,
                        "query_lang": "vi", "lang_pair": f"vi-{c['lang']}", "disease_groups": c["disease_groups"],
                        "generator": r["generator"], "backend": r["backend"],
                        "prompt_version": r["prompt_version"], "runner": r["runner"]})
    for i, q in enumerate(out):
        q["qid"] = f"l{i:05d}"
    write_jsonl(paths.llm_queries, out)
    print(f"merge: {len(out)} câu hỏi từ {len(answers) - skipped - missing} chunk, {skipped} chunk bỏ qua ([]) "
          f"-> {paths.llm_queries}")
    print(f"  lang_pair: {dict(Counter(q['lang_pair'] for q in out))}; generator: "
          f"{dict(Counter(q['generator'] for q in out))}")
    other = Counter(r.get("corpus_version") for r in answers if r.get("corpus_version") not in (None, version))
    for msg, n in (("bản trùng bị bỏ", dups), ("chunk không còn trong corpus", missing),
                   ("chunk đã đổi nội dung từ lúc sinh câu hỏi", changed),
                   (f"chunk sinh từ corpus khác (version {', '.join(map(str, other))}, hiện tại {version})",
                    sum(other.values()))):
        if n:
            print(f"  ! {n} {msg}")


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.queries")
    p.add_argument("--corpus", help="file corpus.jsonl dùng chung (mặc định: $FINETUNE_CORPUS hoặc "
                                    "data/finetune/corpus.jsonl)")
    p.add_argument("--out-dir", help="thư mục kết quả (mặc định: $FINETUNE_OUT_DIR hoặc thư mục chứa corpus)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def selection_args(sp, work=True):
        sp.add_argument("--from", dest="start", type=int, help="số thứ tự chunk bắt đầu (từ 1, xem selection.jsonl)")
        sp.add_argument("--to", dest="end", type=int, help="số thứ tự chunk kết thúc (tính cả chunk này)")
        sp.add_argument("--en-per-group", type=int, default=EN_PER_GROUP)
        if work:
            sp.add_argument("--limit", type=int, help="số chunk tối đa lần này (mặc định: hết khoảng)")
            sp.add_argument("--runner", help="tên runner ghi vào kết quả (mặc định: $FINETUNE_RUNNER hoặc tên máy)")

    c = sub.add_parser("corpus", help="gộp chunk đã process thành corpus.jsonl")
    c.add_argument("--data-dir", type=Path, default=DATA_DIR, help="thư mục chứa <nhóm bệnh>/processed/")
    sub.add_parser("heading", help="câu hỏi có sẵn từ heading / tiêu đề")
    s = sub.add_parser("select", help="ghi selection.jsonl (số thứ tự chunk) và gợi ý chia việc")
    s.add_argument("--parts", type=int, help="gợi ý chia đều thành N khoảng")
    s.add_argument("--en-per-group", type=int, default=EN_PER_GROUP)

    g = sub.add_parser("generate", help="sinh bằng API ngoài hoặc mô hình local")
    g.add_argument("--backend", required=True, choices=list(BACKENDS))
    g.add_argument("--model", required=True)
    g.add_argument("--base-url", help="server tương thích OpenAI (LM Studio, vLLM, OpenRouter, ...)")
    g.add_argument("--generator", help="tên ghi vào kết quả (mặc định: --model)")
    g.add_argument("--workers", type=int, default=4, help="số request song song (local: nên để 1)")
    g.add_argument("--temperature", type=float, default=0.7)
    selection_args(g)

    selection_args(sub.add_parser("manual-export", help="xuất chunk để sinh bằng LLM trong giao diện chat"))
    mi = sub.add_parser("manual-import", help="nhập câu hỏi sinh thủ công")
    mi.add_argument("file")
    mi.add_argument("--generator", required=True, help="tên mô hình đã dùng, ví dụ claude-opus-5-5")
    mi.add_argument("--runner")

    selection_args(sub.add_parser("status", help="tiến độ trong khoảng --from..--to"), work=False)
    sub.add_parser("merge", help="gộp answers/*.jsonl -> queries_llm.jsonl")

    args = p.parse_args()
    paths = Paths.resolve(args.corpus, args.out_dir)
    commands = {"corpus": lambda: build_corpus(paths, args.data_dir), "heading": lambda: heading_queries(paths),
                "select": lambda: select(paths, args), "generate": lambda: run_generate(paths, args),
                "manual-export": lambda: manual_export(paths, args), "manual-import": lambda: manual_import(paths, args),
                "status": lambda: status(paths, args), "merge": lambda: merge(paths)}
    commands[args.cmd]()


if __name__ == "__main__":
    main()
