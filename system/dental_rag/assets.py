"""Tải dữ liệu và mô hình từ Hugging Face vào thư mục làm việc."""

from pathlib import Path

from .config import BASE, BASE_EMBED_REPO, EMBED_DATA_REPO, EMBED_HF_USER, EMBED_SPLITS
from .common import log, read_jsonl


class Assets:
    """Tải đúng phần cần cho lần chạy: mô hình nhúng và dữ liệu của các nhóm trong `groups`, mô hình điều phối và tập
    test SFT khi `need_orchestrator`, bge-m3 gốc khi `need_base`."""

    def __init__(self, work: Path, embed_token: str | None, orch_token: str | None, orchestrator: str, sft_data: str,
                 groups: list[str], need_orchestrator: bool, need_base: bool,
                 tokenizer_only: bool = False):
        self.work, self.embed_token, self.orch_token = work, embed_token, orch_token
        self.orchestrator, self.sft_data = orchestrator, sft_data
        self.tokenizer_only = tokenizer_only  # LLM chạy bằng Ollama: chỉ cần tokenizer để dựng prompt
        self.groups, self.need_orchestrator, self.need_base = groups, need_orchestrator, need_base
        self.data = work / "data"
        self.models = work / "models"
        self.revisions: dict[str, str] = {}

    def _snapshot(self, repo: str, local: Path, token: str | None, repo_type: str = "model",
                  patterns: list[str] | None = None) -> Path:
        from huggingface_hub import HfApi, snapshot_download
        from huggingface_hub.errors import GatedRepoError, RepositoryNotFoundError
        try:
            self.revisions[repo] = HfApi(token=token).repo_info(repo, repo_type=repo_type).sha
        except (RepositoryNotFoundError, GatedRepoError) as e:
            raise SystemExit(f"không đọc được {repo_type} {repo}: sai tên repo, hoặc token không có quyền với repo "
                             f"riêng tư này ({type(e).__name__})")
        except Exception as e:  # noqa: BLE001  lỗi mạng tạm thời: vẫn thử tải (có thể đã có sẵn trong work-dir)
            self.revisions[repo] = f"unknown ({type(e).__name__})"
        log(f"tải {repo_type} {repo} -> {local}")
        snapshot_download(repo, repo_type=repo_type, local_dir=str(local), allow_patterns=patterns, token=token)
        return local

    def download(self):
        # tài khoản embedding: chỉ các nhóm của lần chạy này
        if self.groups:
            self._snapshot(EMBED_DATA_REPO, self.data / "embedding", self.embed_token, "dataset",
                           [f"{g}/{f}" for g in self.groups for f in ("chunks.jsonl", *EMBED_SPLITS)]
                           + [f"emb/bge-m3-ft-{g}/*" for g in self.groups])
            for g in self.groups:
                self._snapshot(f"{EMBED_HF_USER}/bge-m3-ft-{g}", self.models / f"bge-m3-ft-{g}", self.embed_token)
        # tài khoản điều phối
        if self.need_orchestrator:
            self._snapshot(self.sft_data, self.data / "sft", self.orch_token, "dataset", ["test/*.jsonl"])
            self._snapshot(self.orchestrator, self.models / "orchestrator" / self.orchestrator.replace("/", "--"),
                           self.orch_token,
                           patterns=["*.json", "*.jinja", "*.txt", "*.model", "*.tiktoken"] if self.tokenizer_only
                           else None)
        # mô hình công khai
        if self.need_base:
            # chỉ lấy trọng số PyTorch (repo còn có bản ONNX, ColBERT, sparse không dùng tới), ưu tiên safetensors
            from huggingface_hub import HfApi
            files = set(HfApi().list_repo_files(BASE_EMBED_REPO))
            weights = "model.safetensors" if "model.safetensors" in files else "pytorch_model.bin"
            self._snapshot(BASE_EMBED_REPO, self.models / BASE, None,
                           patterns=["config.json", "tokenizer*", "special_tokens_map.json", "sentencepiece.bpe.model",
                                     weights])
    def embed_path(self, model: str) -> Path:
        return self.models / model

    @property
    def orchestrator_path(self) -> Path:
        return self.models / "orchestrator" / self.orchestrator.replace("/", "--")

    def chunks(self, group: str) -> list[dict]:
        return [{"id": c["id"], "doc_id": c.get("doc_id"), "title": c.get("title"), "lang": c.get("lang"),
                 "text": c.get("embed_text") or c.get("passage") or c["text"],  # giống notebook fine-tune
                 "url": c.get("url"), "source": c.get("source")}
                for c in read_jsonl(self.data / "embedding" / group / "chunks.jsonl")]

    def queries(self, group: str, name: str) -> list[dict]:
        path = self.data / "embedding" / group / name
        return read_jsonl(path) if path.exists() else []

    def sft_test(self, name: str) -> list[dict]:
        return read_jsonl(self.data / "sft" / "test" / f"{name}_test.jsonl")

    def downloaded_vectors(self, model: str) -> Path:
        return self.data / "embedding" / "emb" / model
