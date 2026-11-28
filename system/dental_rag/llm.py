"""LLM điều phối: chạy bằng transformers hoặc Ollama, đọc JSON đầu ra, system prompt của 3 chế độ."""

import json
import re
import time
from pathlib import Path

import requests

from .config import FORMATS, MAX_TOKENS, NUM_CTX, OLLAMA_URL, STOP, THINK
from .common import log, torch_mod
from .assets import Assets


class Orchestrator:
    """Mô hình điều phối bằng transformers. Thư mục là adapter LoRA (có adapter_config.json; gộp vào mô hình gốc ghi
    trong đó) hoặc mô hình đầy đủ. Sinh tham lam, tắt thinking, giống lúc chấm điểm trong notebook fine-tune."""

    def __init__(self, path: Path, device: str, quant: str):
        from transformers import AutoModelForImageTextToText, AutoTokenizer
        torch = torch_mod()
        self.device = device
        adapter = (path / "adapter_config.json").exists()
        base = json.loads((path / "adapter_config.json").read_text())["base_model_name_or_path"] if adapter else str(path)
        self.base_model, self.adapter = base, adapter
        self.tokenizer = AutoTokenizer.from_pretrained(str(path) if (path / "tokenizer_config.json").exists() else base)
        kwargs = {"dtype": torch.bfloat16 if device == "cuda" else torch.float32}
        if quant != "none":
            from transformers import BitsAndBytesConfig
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=quant == "4bit", load_in_8bit=quant == "8bit", bnb_4bit_compute_dtype=torch.bfloat16)
            kwargs["device_map"] = {"": 0}
        log(f"nạp mô hình điều phối: {base}" + (f" + adapter {path.name}" if adapter else "")
            + (f" ({quant})" if quant != "none" else ""))
        model = AutoModelForImageTextToText.from_pretrained(base, **kwargs)  # Qwen3.5 đa phương thức: chỉ dùng phần chữ
        if adapter:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, str(path))
            if quant == "none":
                model = model.merge_and_unload()
        if quant == "none":
            model = model.to(device)
        self.model = model.eval()
        stop = [self.tokenizer.convert_tokens_to_ids(t) for t in ("<|im_end|>", "<|endoftext|>")]
        self.stop_ids = [t for t in stop if isinstance(t, int) and t >= 0]
        self.pad_id = self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else self.stop_ids[-1]
        self.last: dict = {}

    def chat(self, system: str, user: str, task: str) -> str:
        torch = torch_mod()
        prompt = self.tokenizer.apply_chat_template(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        ids = self.tokenizer(prompt, add_special_tokens=False, return_tensors="pt")["input_ids"].to(self.device)
        if self.device == "cuda":
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        with torch.no_grad():
            out = self.model.generate(input_ids=ids, attention_mask=torch.ones_like(ids), do_sample=False,
                                      max_new_tokens=MAX_TOKENS[task], eos_token_id=self.stop_ids,
                                      pad_token_id=self.pad_id, use_cache=True)
        if self.device == "cuda":
            torch.cuda.synchronize()
        seconds = time.perf_counter() - t0
        new = out[0, ids.shape[1]:]
        self.last = {"seconds": round(seconds, 3), "prompt_tokens": int(ids.shape[1]), "new_tokens": int(len(new)),
                     "tok_per_s": round(len(new) / seconds, 1) if seconds else None,
                     "hit_max_tokens": int(len(new)) >= MAX_TOKENS[task]}
        return THINK.sub("", self.tokenizer.decode(new, skip_special_tokens=True)).strip()


def load_tokenizer(path: Path):
    """Tokenizer của mô hình điều phối: trong repo nếu có, không thì của mô hình gốc ghi trong adapter_config.json."""
    from transformers import AutoTokenizer
    if (path / "tokenizer_config.json").exists():
        return AutoTokenizer.from_pretrained(str(path))
    return AutoTokenizer.from_pretrained(json.loads((path / "adapter_config.json").read_text())["base_model_name_or_path"])


class Ollama:
    """REST API của Ollama (requests)."""

    def __init__(self, url: str = OLLAMA_URL):
        self.url = url.rstrip("/")

    def get(self, path: str, timeout: float = 30) -> dict:
        r = requests.get(self.url + path, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict, timeout: float = 600, stream: bool = False):
        r = requests.post(self.url + path, json=body, timeout=timeout, stream=stream)
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {path}: HTTP {r.status_code} {r.text[:300]}")
        return r if stream else r.json()

    def version(self) -> str | None:
        try:
            return self.get("/api/version", timeout=5).get("version")
        except requests.RequestException:
            return None

    def has(self, model: str) -> bool:
        names = {m["name"] for m in self.get("/api/tags").get("models", [])}
        return model in names or f"{model}:latest" in names

    def ps(self, model: str) -> dict:
        for m in self.get("/api/ps").get("models", []):
            if m["name"] in (model, f"{model}:latest"):
                size, vram = m.get("size") or 0, m.get("size_vram") or 0
                return {"size_mb": round(size / 2**20), "vram_mb": round(vram / 2**20),
                        # dưới 100 nghĩa là một phần mô hình nằm trên CPU: chậm hơn nhiều
                        "gpu_offload_pct": round(100 * vram / size, 1) if size else None,
                        "context_length": m.get("context_length")}
        return {}

    def show(self, model: str) -> dict:
        d = self.post("/api/show", {"model": model}).get("details", {})
        return {"family": d.get("family"), "parameter_size": d.get("parameter_size"),
                "quantization": d.get("quantization_level"), "format": d.get("format")}


def ensure_ollama_model(name: str, gguf_repo: str | None, gguf_file: str | None, token: str | None, work: Path,
                        url: str = OLLAMA_URL) -> Ollama:
    """Kiểm tra Ollama đang chạy và đã có mô hình `name`; chưa có thì tải file GGUF từ Hugging Face và `ollama create`.
    Modelfile không có TEMPLATE: prompt được dựng sẵn bằng tokenizer (chế độ raw), giống hệt lúc fine-tune."""
    client = Ollama(url)
    if client.version() is None:
        raise SystemExit(f"không gọi được Ollama ở {url}: cài Ollama và chạy `ollama serve` trước")
    if client.has(name):
        return client
    if not (gguf_repo and gguf_file):
        raise SystemExit(f"Ollama chưa có mô hình {name}: truyền --gguf-repo và --gguf-file để tự tạo, hoặc tạo bằng "
                         f"`ollama create {name} -f <Modelfile>`")
    import subprocess
    from huggingface_hub import hf_hub_download
    folder = work / "gguf"
    log(f"tải {gguf_repo}/{gguf_file}")
    path = Path(hf_hub_download(gguf_repo, gguf_file, token=token, local_dir=str(folder)))
    modelfile = folder / f"{name}.Modelfile"
    modelfile.write_text(f"FROM {path.resolve().as_posix()}\n" + "".join(f'PARAMETER stop "{s}"\n' for s in STOP)
                         + "PARAMETER temperature 0\n", encoding="utf-8")
    log(f"ollama create {name}")
    subprocess.run(["ollama", "create", name, "-f", str(modelfile)], check=True)
    return client


class OllamaOrchestrator:
    """Mô hình điều phối chạy bằng Ollama (GGUF, kernel llama.cpp): cùng cách chạy với hệ thống thật. Prompt dựng bằng
    chat template của tokenizer (thinking tắt), gửi qua /api/generate ở chế độ raw, nên giống hệt prompt lúc fine-tune.
    ROUTE, CHECK ép JSON schema bằng `format` như lúc chạy thật (tắt bằng use_format=False). Sinh tham lam."""

    def __init__(self, client: Ollama, model: str, tokenizer_path: Path, num_ctx: int = NUM_CTX,
                 use_format: bool = True):
        self.client, self.model, self.num_ctx, self.use_format = client, model, num_ctx, use_format
        self.tokenizer = load_tokenizer(tokenizer_path)
        self.base_model, self.adapter, self.backend = f"ollama:{model}", False, "ollama"
        log(f"nạp mô hình điều phối trên Ollama: {model}")
        t0 = time.perf_counter()
        data = client.post("/api/generate", {"model": model, "keep_alive": "60m", "options": {"num_ctx": num_ctx}})
        self.load_s = round(time.perf_counter() - t0, 2)
        self.info = {"ollama_version": client.version(), "load_s": self.load_s,
                     "load_duration_s": round((data.get("load_duration") or 0) / 1e9, 3), **client.show(model),
                     "ps": client.ps(model)}
        if (self.info["ps"].get("gpu_offload_pct") or 0) < 100:
            log(f"  chú ý: chỉ {self.info['ps'].get('gpu_offload_pct')}% mô hình nằm trên GPU (phần còn lại trên CPU)")
        self.last: dict = {}

    def chat(self, system: str, user: str, task: str, on_token=None) -> str:
        """`on_token(text)`: gọi với từng mẩu chữ Ollama trả về, để hiển thị dần (không ảnh hưởng kết quả)."""
        prompt = self.tokenizer.apply_chat_template(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        body = {"model": self.model, "prompt": prompt, "raw": True, "stream": True, "keep_alive": "60m",
                "options": {"temperature": 0, "seed": 42, "num_ctx": self.num_ctx, "num_predict": MAX_TOKENS[task],
                            "stop": STOP}}
        if self.use_format and FORMATS[task]:
            body["format"] = FORMATS[task]
        t0 = time.perf_counter()
        first, parts, final = None, [], {}
        with self.client.post("/api/generate", body, stream=True) as r:
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                if chunk.get("response"):
                    first = first or time.perf_counter()
                    parts.append(chunk["response"])
                    if on_token is not None:
                        on_token(chunk["response"])
                if chunk.get("done"):
                    final = chunk
        seconds = time.perf_counter() - t0
        n_prompt, n_new = final.get("prompt_eval_count") or 0, final.get("eval_count") or 0
        prompt_s, eval_s = (final.get("prompt_eval_duration") or 0) / 1e9, (final.get("eval_duration") or 0) / 1e9
        self.last = {"seconds": round(seconds, 3), "ttft_s": round((first or time.perf_counter()) - t0, 3),
                     "prompt_tokens": n_prompt, "new_tokens": n_new,
                     "tok_per_s": round(n_new / eval_s, 1) if eval_s else None,
                     "prefill_tok_per_s": round(n_prompt / prompt_s, 1) if prompt_s else None,
                     "hit_max_tokens": final.get("done_reason") == "length"}
        return THINK.sub("", "".join(parts)).strip()


def make_llm(args, assets: "Assets"):
    """LLM điều phối theo --llm-backend."""
    if args.llm_backend == "transformers":
        return Orchestrator(assets.orchestrator_path, args.device, args.quant)
    client = ensure_ollama_model(args.ollama_model, args.gguf_repo, args.gguf_file, assets.orch_token, assets.work,
                                 args.ollama_url)
    return OllamaOrchestrator(client, args.ollama_model, assets.orchestrator_path, args.num_ctx, not args.no_format)


def parse_json(text: str) -> dict | None:
    text = re.sub(r"^`{3}(?:json)?\s*|\s*`{3}$", "", THINK.sub("", text).strip())
    match = re.search(r"\{.*\}", text, re.S)
    for candidate in (text, match.group(0) if match else None):
        if not candidate:
            continue
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            pass
    return None


def system_prompts(assets: Assets) -> dict[str, str]:
    """System prompt của 3 chế độ, lấy từ tập test SFT: đúng bản đã dùng khi fine-tune."""
    return {task: assets.sft_test(task)[0]["messages"][0]["content"] for task in ("route", "check", "answer")}
