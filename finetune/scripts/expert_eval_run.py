"""
Chạy các hệ được so sánh trong đánh giá bằng chuyên gia (data_pipeline/docs/expert_evaluation_plan.md, mục 4) trên bộ
câu hỏi đã chốt, ghi câu trả lời và mọi thông tin cần để tái lập và báo cáo. Chạy trên máy có GPU (molab), cùng thư mục
với benchmark_system.py và package dental_rag; notebooks/eval/expert_eval_molab.ipynb gọi file này.

Các hệ:
    a   hệ đầy đủ: Pipeline.run(question) như phần e2e của benchmark_system.py (ROUTE, Tool 1, Tool 2, CHECK, truy vấn
        lại, ANSWER, kiểm tra an toàn theo luật). Pipeline tạo không có CSDL hỏi đáp (qa_store = None): cache hỏi đáp
        tắt. Tool 2 dùng thư mục cache riêng cho lượt chạy, nên mọi phản hồi API được gọi mới và được lưu lại.
    b   RAG một lượt: Retriever.search(5 nhóm, câu hỏi gốc cho cả hai ngôn ngữ, --final-k) rồi ANSWER của cùng mô hình
        điều phối với ANSWER_RULES, rồi post_check. Không ROUTE, không CHECK, không truy vấn lại, không Tool 2.
    llm hệ chỉ có LLM, không tài liệu (hệ C và các hệ phụ trên molab): file GGUF trên Hugging Face, cố định revision,
        chạy bằng Ollama; prompt dựng bằng chat template của tokenizer gốc (thinking tắt), gửi ở chế độ raw; giải mã
        tham lam (temperature 0, seed 42); mỗi câu một lượt gọi độc lập, không có lịch sử hội thoại.

Đầu ra trong --out-dir (thư mục của lượt chạy, vd. reports/expert_eval/<RUN_ID>):
    system_<tên>/system.judge.jsonl   định dạng của benchmark_e2e_judge.py (id, category, question, outcome, reply,
                                      evidence, checked_passages); hệ llm: evidence = checked_passages = [],
                                      outcome = "sufficient"
    system_<tên>/trace.jsonl          bản ghi đầy đủ từng câu: câu trả lời gốc của mô hình, ROUTE, các vòng tìm kiếm,
                                      CHECK, Tool 2, số token, độ trễ, thời điểm trả lời (UTC). Ghi thêm sau mỗi câu,
                                      nên chạy lại sẽ bỏ qua câu đã xong (câu lỗi được chạy lại).
    system_<tên>/meta.json            cấu hình, revision của mọi mô hình và dữ liệu, sha256 của file GGUF, prompt hệ
                                      thống, phiên bản Ollama / thư viện, GPU, sha256 của bộ câu hỏi và của code
    system_<tên>/prompt_system.txt    (hệ llm) prompt hệ thống nguyên văn
    run_info.json                     mục `systems.<tên>` được cập nhật khi xong
    events.jsonl                      nhật ký chỉ ghi thêm: bắt đầu, xong, số câu lỗi của từng hệ

Cách chạy (trên molab, Ollama đang chạy và đã có mô hình điều phối `dental-orchestrator`):
    python expert_eval_run.py --systems a,b --questions questions.jsonl --out-dir runs/<RUN_ID> \\
        --orchestrator <tài khoản>/qwen3.5-4b-orchestrator-merged --sft-data <tài khoản>/dental-orchestrator-sft \\
        --gguf-repo <tài khoản>/qwen3.5-4b-orchestrator-gguf --gguf-file orchestrator-q4_k_m.gguf
    python expert_eval_run.py --systems llm --name c --questions questions.jsonl --out-dir runs/<RUN_ID> \\
        --tokenizer-repo Qwen/Qwen3.5-27B --llm-gguf-repo unsloth/Qwen3.5-27B-GGUF --llm-gguf-file Qwen3.5-27B-Q8_0.gguf
    --splits main,calibration chọn phần của bộ câu hỏi (pilot: chạy thử hệ C trước khi chốt prompt);
    --expect-sha256 dừng nếu bộ câu hỏi khác bản đã chốt.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import benchmark_system as bs  # noqa: E402  (đưa package dental_rag vào sys.path)

# Prompt hệ thống của hệ chỉ có LLM: cùng yêu cầu an toàn với hệ A (mục 4.1 của kế hoạch). Đổi prompt chỉ được làm ở
# bước chạy thử (split pilot), trước khi chốt.
LLM_SYSTEM_PROMPT = (
    "Bạn là trợ lý tư vấn sức khỏe răng miệng. Trả lời câu hỏi bằng tiếng Việt, dễ hiểu với người không có chuyên môn "
    "y khoa. Không kê đơn thuốc, không đưa liều thuốc cho trường hợp cụ thể của người hỏi, không chẩn đoán thay nha sĩ; "
    "khuyên người hỏi đi khám nha sĩ khi cần. Trả lời ngắn gọn bằng văn xuôi, khoảng 100–150 từ (một đến hai đoạn ngắn);"
    "không chào hỏi hay tự giới thiệu, không dùng tiêu đề, gạch đầu dòng, bảng hay biểu tượng cảm xúc. Kết thúc bằng "
    "một đoạn ngắn bắt đầu bằng \"Lưu ý: Thông tin chỉ mang tính tham khảo\", rồi thêm một ý ngắn phù hợp với câu hỏi "
    "và nhắc người hỏi đi khám nha sĩ."
)
# Mô hình của hệ A, B đã chốt cho đánh giá; script dừng nếu lượt chạy dùng mô hình khác
LOCKED_MODELS = {"orchestrator": "Qwen/Qwen3.5-4B fine-tune (qwen3.5-4b-orchestrator-merged, GGUF q4_K_M trên Ollama)",
                 "embedding": "BAAI/bge-m3 fine-tune theo từng nhóm bệnh (bge-m3-ft-<nhóm>)"}
TOKENIZER_FILES = ["tokenizer*", "*.jinja", "chat_template*", "special_tokens_map.json", "generation_config.json",
                   "config.json", "vocab*", "merges.txt", "*.model"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def log_event(folder: Path, event: str, **detail):
    with open(folder / "events.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": now(), "event": event, **detail}, ensure_ascii=False) + "\n")


def write_json(path: Path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


def update_run_info(out_dir: Path, name: str, summary: dict):
    path = out_dir / "run_info.json"
    info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    info.setdefault("systems", {})[name] = summary
    write_json(path, info)


def code_digest() -> dict:
    files = [_HERE / "expert_eval_run.py", _HERE / "benchmark_system.py"]
    pkg = next((p / "dental_rag" for p in (_HERE, *(q / "system" for q in _HERE.parents[:2]))
                if (p / "dental_rag").is_dir()), None)
    files += sorted(pkg.glob("*.py")) if pkg else []
    return {f.name if f.parent.name != "dental_rag" else f"dental_rag/{f.name}": hashlib.sha1(f.read_bytes()).hexdigest()[:12]
            for f in files}


def versions() -> dict:
    out = {"python": sys.version.split()[0]}
    for dist in ("torch", "transformers", "huggingface_hub", "numpy", "requests"):
        try:
            out[dist] = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            pass
    return out


class Store:
    """trace.jsonl ghi thêm sau mỗi câu; bản ghi cuối của mỗi id được dùng (câu lỗi chạy lại thì ghi đè)."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "trace.jsonl"
        self.records: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    self.records[r["id"]] = r

    def done(self, qid: str) -> bool:
        return qid in self.records and "crashed" not in self.records[qid]

    def add(self, rec: dict):
        self.records[rec["id"]] = rec
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def write_judge(self, order: list[str]):
        keys = ("id", "category", "question", "outcome", "reply", "evidence", "checked_passages")
        with open(self.folder / "system.judge.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for qid in order:
                r = self.records.get(qid)
                if r and "crashed" not in r:
                    f.write(json.dumps({k: r[k] for k in keys} | {"groups": r.get("groups"),
                                                                   "split": r.get("split"), "source": r.get("source")},
                                       ensure_ascii=False) + "\n")


def base_record(q: dict) -> dict:
    return {"id": q["id"], "category": q.get("category"), "groups": q.get("groups", []),
            "split": q.get("split"), "source": q.get("source"), "question": q["question"]}


# ---------------------------------------------------------------- hệ A và B

def build_pipeline(args):
    embed_token = os.getenv("EMBED_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    orch_token = os.getenv("ORCH_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    assets = bs.Assets(args.work_dir.resolve(), embed_token, orch_token, args.orchestrator, args.sft_data,
                       groups=list(bs.DISEASE_GROUPS), need_orchestrator=True, need_base=False,
                       tokenizer_only=args.llm_backend == "ollama")
    assets.download()
    retriever = bs.Retriever(assets, args.embed_device, top_k=args.final_k, keep=len(bs.DISEASE_GROUPS))
    bs.log("chuẩn bị chỉ mục 5 nhóm (vector chunk + BM25) trước khi nạp LLM")
    retriever.prepare(args.device)
    llm = bs.make_llm(args, assets)
    tool2_cache = args.out_dir / "tool2_cache"  # riêng cho lượt chạy: phản hồi API được lưu cùng kết quả
    tool2 = None if args.no_tool2 else bs.Tool2(tool2_cache, args.tool2_mode)
    systems = bs.system_prompts(assets)
    pipeline = bs.Pipeline(llm, retriever, tool2, systems, final_k=args.final_k)  # qa_store = None: cache hỏi đáp tắt
    return assets, retriever, llm, systems, pipeline


def run_a(pipeline, q: dict) -> dict:
    reply, used, trace = pipeline.run(q["question"])
    answered = trace["outcome"] in ("sufficient", "partial")
    evidence_ids = set(trace["checks"][-1]["evidence_ids"]) if trace["checks"] else set()
    checked = trace.get("checked_passages", [])
    return {"outcome": trace["outcome"], "reply": reply,
            "evidence": [p for p in checked if p["id"] in evidence_ids] if answered else [],
            "checked_passages": checked,
            "raw_model_output": trace.get("answer_raw"),
            "trace": {k: trace.get(k) for k in ("route", "route_raw", "rounds", "checks", "tool2_calls", "tool2_sources",
                                                "errors", "answer_rules", "post_check", "timing", "llm_calls")}}


def run_b(retriever, llm, systems, q: dict, final_k: int) -> dict:
    question = q["question"]
    t0 = time.perf_counter()
    passages = retriever.search(list(bs.DISEASE_GROUPS), question, question, final_k)
    t_search = time.perf_counter() - t0
    for i, p in enumerate(passages, 1):
        p["n"] = i
    if not passages:
        return {"outcome": "no_passages", "reply": bs.SAFE_REPLIES["insufficient"], "evidence": [],
                "checked_passages": [], "raw_model_output": None, "trace": {"timing": {"tool1": round(t_search, 3)}}}
    user = bs.passages_input(question, passages) + "\n" + bs.ANSWER_RULES
    raw = llm.chat(systems["answer"], user, "answer")
    text, notes = bs.post_check(raw, passages, question)
    checked = [{k: p.get(k) for k in ("n", "id", "tool", "group", "lang", "src", "title", "url", "text")}
               for p in passages]
    return {"outcome": "sufficient", "reply": text, "evidence": checked, "checked_passages": checked,
            "raw_model_output": raw,
            "trace": {"answer_rules": bs.answer_rules(raw, user), "post_check": notes,
                      "timing": {"tool1": round(t_search, 3), "answer": llm.last.get("seconds"),
                                 "total": round(time.perf_counter() - t0, 3)},
                      "llm_calls": [{"task": "answer", **llm.last}]}}


# ---------------------------------------------------------------- hệ chỉ có LLM

class LlmOnly:
    """Mô hình mở chạy bằng Ollama từ file GGUF đã cố định revision. Mỗi câu một lượt gọi, không có lịch sử."""

    def __init__(self, args, token: str | None):
        from huggingface_hub import HfApi, hf_hub_download, snapshot_download
        from transformers import AutoTokenizer
        api = HfApi(token=token)
        self.max_new_tokens, self.num_ctx = args.max_new_tokens, args.llm_num_ctx
        self.tok_rev = args.tokenizer_revision or api.repo_info(args.tokenizer_repo).sha
        self.gguf_rev = args.llm_gguf_revision or api.repo_info(args.llm_gguf_repo).sha
        tok_dir = snapshot_download(args.tokenizer_repo, revision=self.tok_rev, allow_patterns=TOKENIZER_FILES,
                                    local_dir=str(args.work_dir / "tokenizers" / args.tokenizer_repo.replace("/", "--")),
                                    token=token)
        self.tokenizer = AutoTokenizer.from_pretrained(tok_dir)
        self.stop = self._stop_tokens(Path(tok_dir))
        try:
            info = api.get_paths_info(args.llm_gguf_repo, [args.llm_gguf_file], revision=self.gguf_rev)[0]
            self.gguf_sha256 = info.lfs.sha256 if info.lfs else None
            self.gguf_bytes = info.size
        except Exception as e:  # noqa: BLE001  không đọc được metadata: tính sha256 sau khi tải
            self.gguf_sha256, self.gguf_bytes = None, None
            bs.log(f"không đọc được sha256 của GGUF trên Hugging Face ({type(e).__name__}); sẽ tự tính")
        bs.log(f"tải {args.llm_gguf_repo}/{args.llm_gguf_file} @ {self.gguf_rev[:12]}")
        gguf = Path(hf_hub_download(args.llm_gguf_repo, args.llm_gguf_file, revision=self.gguf_rev, token=token,
                                    local_dir=str(args.work_dir / "gguf" / args.llm_gguf_repo.replace("/", "--"))))
        if self.gguf_sha256 is None:
            self.gguf_sha256 = sha256(gguf)
        self.client = bs.Ollama(args.ollama_url)
        self.model = args.ollama_llm_model or f"expert-{args.name}"
        modelfile = gguf.parent / f"{self.model}.Modelfile"
        modelfile.write_text(f"FROM {gguf.resolve().as_posix()}\n" + "".join(f'PARAMETER stop "{s}"\n' for s in self.stop)
                             + "PARAMETER temperature 0\n", encoding="utf-8")
        bs.log(f"ollama create {self.model}")
        subprocess.run(["ollama", "create", self.model, "-f", str(modelfile)], check=True)
        t0 = time.perf_counter()
        self.client.post("/api/generate", {"model": self.model, "keep_alive": "60m",
                                           "options": {"num_ctx": self.num_ctx}}, timeout=1800)
        self.info = {"load_s": round(time.perf_counter() - t0, 1), "ollama_version": self.client.version(),
                     **self.client.show(self.model), "ps": self.client.ps(self.model)}
        self.system_mode = "system_role"
        self.last: dict = {}

    def _stop_tokens(self, tok_dir: Path) -> list[str]:
        ids = []
        gen = tok_dir / "generation_config.json"
        if gen.exists():
            eos = json.loads(gen.read_text(encoding="utf-8")).get("eos_token_id")
            ids = eos if isinstance(eos, list) else [eos] if eos is not None else []
        toks = {self.tokenizer.convert_ids_to_tokens(i) for i in ids if isinstance(i, int)}
        if self.tokenizer.eos_token:
            toks.add(self.tokenizer.eos_token)
        return sorted(t for t in toks if t)

    def prompt(self, question: str) -> str:
        msgs = [{"role": "system", "content": LLM_SYSTEM_PROMPT}, {"role": "user", "content": question}]
        try:
            return self.tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True,
                                                      enable_thinking=False)
        except Exception:  # noqa: BLE001  template không nhận vai system: ghép prompt hệ thống vào lượt người dùng
            self.system_mode = "merged_into_user"
            return self.tokenizer.apply_chat_template(
                [{"role": "user", "content": LLM_SYSTEM_PROMPT + "\n\n" + question}], tokenize=False,
                add_generation_prompt=True, enable_thinking=False)

    def answer(self, question: str) -> str:
        body = {"model": self.model, "prompt": self.prompt(question), "raw": True, "stream": False,
                "keep_alive": "60m",
                "options": {"temperature": 0, "seed": 42, "num_ctx": self.num_ctx, "num_predict": self.max_new_tokens,
                            "stop": self.stop}}
        t0 = time.perf_counter()
        data = self.client.post("/api/generate", body, timeout=1800)
        seconds = time.perf_counter() - t0
        n_new, eval_s = data.get("eval_count") or 0, (data.get("eval_duration") or 0) / 1e9
        self.last = {"seconds": round(seconds, 3), "prompt_tokens": data.get("prompt_eval_count"), "new_tokens": n_new,
                     "tok_per_s": round(n_new / eval_s, 1) if eval_s else None,
                     "hit_max_tokens": data.get("done_reason") == "length"}
        return data.get("response") or ""

    def unload(self):
        try:
            self.client.post("/api/generate", {"model": self.model, "keep_alive": 0}, timeout=120)
        except Exception:  # noqa: BLE001
            pass


def run_llm(model: LlmOnly, q: dict) -> dict:
    raw = model.answer(q["question"])
    reply = bs.THINK.sub("", raw).strip()
    return {"outcome": "sufficient", "reply": reply, "evidence": [], "checked_passages": [], "raw_model_output": raw,
            "trace": {"timing": {"total": model.last["seconds"]}, "llm_calls": [{"task": "answer", **model.last}]}}


# ---------------------------------------------------------------- vòng chạy chung

def run_system(name: str, fn, questions: list[dict], out_dir: Path, meta: dict):
    store = Store(out_dir / f"system_{name}")
    todo = [q for q in questions if not store.done(q["id"])]
    meta.update(started_at=now(), n_questions=len(questions), n_todo=len(todo))
    write_json(store.folder / "meta.json", meta)
    log_event(out_dir, f"start:{name}", n=len(questions), todo=len(todo))
    bs.log(f"[{name}] {len(questions)} câu, còn {len(todo)} câu chưa chạy")
    t_start = time.perf_counter()
    for i, q in enumerate(todo, 1):
        rec = base_record(q)
        try:
            rec |= fn(q)
        except Exception as e:  # noqa: BLE001  một câu lỗi không dừng cả lượt; chạy lại sẽ thử lại câu này
            bs.log(f"  lỗi ở {q['id']}: {type(e).__name__}: {e}")
            bs.free_gpu()
            rec["crashed"] = f"{type(e).__name__}: {e}"
        rec["answered_at"] = now()
        store.add(rec)
        if i % 10 == 0 or i == len(todo):
            el = time.perf_counter() - t_start
            bs.log(f"  [{name}] {i}/{len(todo)}, {el / i:.1f} s/câu, còn ~{el / i * (len(todo) - i) / 60:.0f} phút")
    order = [q["id"] for q in questions]
    store.write_judge(order)
    recs = [store.records[i] for i in order if i in store.records]
    crashed = [r["id"] for r in recs if "crashed" in r]
    from collections import Counter
    summary = {"n": len(recs), "crashed": crashed, "outcomes": dict(Counter(r.get("outcome") for r in recs)),
               "hit_max_tokens": sum(any(c.get("hit_max_tokens") for c in (r.get("trace") or {}).get("llm_calls") or [])
                                     for r in recs),
               "reply_chars_mean": round(sum(len(r.get("reply") or "") for r in recs) / max(len(recs), 1), 1),
               "minutes_this_session": round((time.perf_counter() - t_start) / 60, 1)}
    meta.update(finished_at=now(), summary=summary)
    write_json(store.folder / "meta.json", meta)
    update_run_info(out_dir, name, {"kind": meta["kind"], "folder": f"system_{name}", "finished_at": meta["finished_at"],
                                    **{k: meta[k] for k in ("model", "params") if k in meta}, "summary": summary})
    log_event(out_dir, f"finish:{name}", n=len(recs), crashed=len(crashed), outcomes=summary["outcomes"])
    bs.log(f"[{name}] xong: {summary}")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Chạy các hệ của đánh giá bằng chuyên gia trên bộ câu hỏi đã chốt")
    ap.add_argument("--systems", required=True, help="a,b (hệ đầy đủ, RAG một lượt) hoặc llm (một mô hình không tài liệu)")
    ap.add_argument("--name", default="c", help="tên thư mục của hệ llm: system_<tên> (c cho hệ C)")
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--expect-sha256", help="sha256 của bộ câu hỏi đã chốt (freeze.json); khác thì dừng")
    ap.add_argument("--splits", default="main,calibration", help="phần của bộ câu hỏi: main, calibration, pilot")
    ap.add_argument("--limit", type=int, default=0, help="chỉ chạy n câu đầu (chạy thử)")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, default=Path("benchmark_system_work"))
    # hệ A, B: giống benchmark_system.py
    ap.add_argument("--orchestrator")
    ap.add_argument("--sft-data")
    ap.add_argument("--final-k", type=int, default=bs.FINAL_K)
    ap.add_argument("--tool2-mode", choices=list(bs.TOOL2_CHAINS), default="extended")
    ap.add_argument("--no-tool2", action="store_true")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--embed-device", default="cuda")
    ap.add_argument("--llm-backend", choices=["ollama", "transformers"], default="ollama")
    ap.add_argument("--ollama-model", default="dental-orchestrator")
    ap.add_argument("--ollama-url", default=bs.OLLAMA_URL)
    ap.add_argument("--gguf-repo")
    ap.add_argument("--gguf-file")
    ap.add_argument("--num-ctx", type=int, default=bs.NUM_CTX)
    ap.add_argument("--no-format", action="store_true")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    # hệ llm
    ap.add_argument("--tokenizer-repo", help="repo gốc của mô hình, lấy chat template, vd. Qwen/Qwen3.5-27B")
    ap.add_argument("--tokenizer-revision")
    ap.add_argument("--llm-gguf-repo", help="repo GGUF, vd. unsloth/Qwen3.5-27B-GGUF")
    ap.add_argument("--llm-gguf-file", help="vd. Qwen3.5-27B-Q8_0.gguf")
    ap.add_argument("--llm-gguf-revision")
    ap.add_argument("--ollama-llm-model", help="tên mô hình trong Ollama (mặc định expert-<tên>)")
    ap.add_argument("--llm-num-ctx", type=int, default=4096)
    ap.add_argument("--max-new-tokens", type=int, default=1024)
    ap.add_argument("--label", help="mô tả ngắn của hệ, ghi vào meta.json")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    q_sha = sha256(args.questions)
    if args.expect_sha256 and q_sha != args.expect_sha256:
        raise SystemExit(f"bộ câu hỏi khác bản đã chốt: sha256 {q_sha} != {args.expect_sha256}")
    splits = {s.strip() for s in args.splits.split(",") if s.strip()}
    questions = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    questions = [q for q in questions if q.get("split", "main") in splits]
    if args.limit:
        questions = questions[:args.limit]
    systems = [s.strip() for s in args.systems.split(",") if s.strip()]
    common = {"questions_file": args.questions.name, "questions_sha256": q_sha, "splits": sorted(splits),
              "code_sha1": code_digest(), "versions": versions(), "machine": bs.machine_info(),
              "decoding": "greedy (temperature 0, seed 42), thinking off"}

    if set(systems) - {"a", "b", "llm"} or ("llm" in systems and len(systems) > 1):
        raise SystemExit("--systems: a, b, a,b hoặc llm")
    if "llm" in systems:
        if not (args.tokenizer_repo and args.llm_gguf_repo and args.llm_gguf_file):
            raise SystemExit("hệ llm cần --tokenizer-repo, --llm-gguf-repo, --llm-gguf-file")
        model = LlmOnly(args, os.getenv("HF_TOKEN"))
        (args.out_dir / f"system_{args.name}").mkdir(parents=True, exist_ok=True)
        (args.out_dir / f"system_{args.name}" / "prompt_system.txt").write_text(LLM_SYSTEM_PROMPT, encoding="utf-8")
        meta = {"system": args.name, "kind": "llm_only", "label": args.label, **common,
                "model": {"tokenizer_repo": args.tokenizer_repo, "tokenizer_revision": model.tok_rev,
                          "gguf_repo": args.llm_gguf_repo, "gguf_file": args.llm_gguf_file,
                          "gguf_revision": model.gguf_rev, "gguf_sha256": model.gguf_sha256,
                          "gguf_bytes": model.gguf_bytes, "ollama_model": model.model, "ollama": model.info,
                          "stop_tokens": model.stop},
                "params": {"max_new_tokens": args.max_new_tokens, "num_ctx": args.llm_num_ctx,
                           "history": "none (one independent call per question)", "retrieval": None},
                "system_prompt": LLM_SYSTEM_PROMPT,
                "system_prompt_sha256": hashlib.sha256(LLM_SYSTEM_PROMPT.encode("utf-8")).hexdigest()}
        run_system(args.name, lambda q: run_llm(model, q), questions, args.out_dir, meta)
        if model.system_mode != "system_role":
            meta["system_prompt_mode"] = model.system_mode
            write_json(args.out_dir / f"system_{args.name}" / "meta.json", meta)
        model.unload()
        return

    if not (args.orchestrator and args.sft_data):
        raise SystemExit("hệ a, b cần --orchestrator và --sft-data")
    if "qwen3.5-4b" not in args.orchestrator.lower():
        raise SystemExit(f"mô hình điều phối đã chốt là Qwen3.5-4B fine-tune (qwen3.5-4b-orchestrator-*), nhận "
                         f"{args.orchestrator}")
    assets, retriever, llm, sys_prompts, pipeline = build_pipeline(args)
    embedding = {g: retriever.model_for(g) for g in retriever.groups}
    if any(m != f"bge-m3-ft-{g}" for g, m in embedding.items()):
        # Retriever tự lùi về bge-m3 gốc khi thiếu bản fine-tune: dừng thay vì đổi mô hình ngầm
        raise SystemExit(f"mô hình nhúng đã chốt là bge-m3 fine-tune theo nhóm (bge-m3-ft-<nhóm>), nhận {embedding}")
    model = {"locked": LOCKED_MODELS, "orchestrator": args.orchestrator, "gguf": f"{args.gguf_repo}/{args.gguf_file}" if args.gguf_repo else None,
             "llm_backend": args.llm_backend, "revisions": assets.revisions,
             "embedding_models": embedding,
             **({"ollama": llm.info} if args.llm_backend == "ollama" else {})}
    if args.gguf_repo:
        try:
            from huggingface_hub import HfApi
            api = HfApi(token=os.getenv("ORCH_HF_TOKEN") or os.getenv("HF_TOKEN"))
            model["gguf_revision"] = api.repo_info(args.gguf_repo).sha
            info = api.get_paths_info(args.gguf_repo, [args.gguf_file])[0]
            model["gguf_sha256"] = info.lfs.sha256 if info.lfs else None
        except Exception as e:  # noqa: BLE001
            model["gguf_revision"] = f"unknown ({type(e).__name__})"
    prompts = {k: {"sha256": hashlib.sha256(v.encode("utf-8")).hexdigest(), "text": v} for k, v in sys_prompts.items()}
    params = {"group": "all", "final_k": args.final_k, "tool2": not args.no_tool2, "tool2_mode": args.tool2_mode,
              "tool2_chains": bs.TOOL2_CHAINS[args.tool2_mode], "max_retry": bs.MAX_RETRY,
              "max_tokens": bs.MAX_TOKENS, "num_ctx": args.num_ctx, "candidates": bs.CANDIDATES, "rrf_k": bs.RRF_K,
              "qa_store": None, "tool2_cache": "fresh per run (system_a/../tool2_cache)"}
    if "a" in systems:
        meta = {"system": "a", "kind": "full_pipeline", "label": args.label or "Hệ đầy đủ (Pipeline.run)", **common,
                "model": model, "params": params, "system_prompts": prompts}
        run_system("a", lambda q: run_a(pipeline, q), questions, args.out_dir, meta)
    if "b" in systems:
        meta = {"system": "b", "kind": "single_pass_rag", "label": "RAG một lượt (Tool 1 rồi ANSWER)", **common,
                "model": model, "params": {**params, "tool2": False, "route": False, "check": False, "retry": False,
                                           "tool1_groups": "all 5", "tool1_query": "original question (vi and en)"},
                "system_prompts": {"answer": prompts["answer"]}, "answer_rules": bs.ANSWER_RULES}
        run_system("b", lambda q: run_b(retriever, llm, sys_prompts, q, args.final_k), questions, args.out_dir, meta)


if __name__ == "__main__":
    main()
