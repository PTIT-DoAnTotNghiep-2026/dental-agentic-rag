# Package dental_rag (thư mục system/) được cài vào môi trường: pip install -e system
import logging
import os

from ..db.database import INIT_SQL
from .mock_pipeline import MockPipeline
from .settings import settings

logger = logging.getLogger("dental_web.pipeline_manager")


class PipelineManager:
    def __init__(self):
        self.pipeline = None
        self.assets = None
        self.retriever = None
        self.llm = None
        self.tool2 = None
        self.qa_store = None
        self.kb_ingestor = None
        self.is_ready = False
        self.init_error: str | None = None
        self.ollama_connected = False
        self.db_connected = False
        self.db_conn = None
        self.mock_mode = False

    def check_ollama(self) -> bool:
        from dental_rag.llm import Ollama
        try:
            client = Ollama(settings.OLLAMA_URL)
            ver = client.version()
            self.ollama_connected = ver is not None
            return self.ollama_connected
        except Exception:
            self.ollama_connected = False
            return False

    def init_knowledge_db(self):
        """Kết nối PostgreSQL, tạo bảng còn thiếu và đồng bộ kho tri thức của Tool 1 (đoạn văn, thứ tự đoạn trong
        nhóm, vector). Lần đầu nạp khoảng 22.500 đoạn; các lần sau bỏ qua nhóm có dữ liệu không đổi."""
        from dental_rag.config import DISEASE_GROUPS
        from dental_rag.embedding import Embedder
        from dental_rag.kb_ingest import KBIngestor
        from dental_rag.kb_store import backfill_missing_embeddings, ensure_kb_tables, sync_knowledge
        from dental_rag.pg_retriever import PgRetriever
        from dental_rag.qa_store import connect, ensure_schema

        self.db_conn = connect(settings.database_url)
        ensure_schema(self.db_conn, INIT_SQL)
        ensure_kb_tables(self.db_conn, INIT_SQL)
        self.db_connected = True
        self.kb_ingestor = KBIngestor(self.db_conn)
        # Tool 1 dùng kết nối riêng: truy vấn của nó chạy trong luồng pipeline, tách khỏi phần ghi của CSDL hỏi đáp
        self.retriever = PgRetriever(self.assets, connect(settings.database_url), device=settings.E2E_EMBED_DEVICE,
                                     top_k=settings.FINAL_K, keep=settings.EMBED_KEEP,
                                     reconnect=lambda: connect(settings.database_url))
        logger.info("Đồng bộ kho tri thức Tool 1 vào PostgreSQL...")
        embedder_factory = lambda model: Embedder(self.assets.embed_path(model), settings.E2E_EMBED_DEVICE)
        synced = sync_knowledge(self.db_conn, self.assets, DISEASE_GROUPS, self.retriever.model_for, embedder_factory)
        logger.info("Kho tri thức: nạp mới %s; không đổi, bỏ qua %s",
                    [g for g, done in synced.items() if done] or "-",
                    [g for g, done in synced.items() if not done] or "-")
        try:
            bf = backfill_missing_embeddings(self.db_conn, embedder_factory)
            if bf["embedded"]:
                logger.info("Đã nhúng bổ sung %d đoạn duyệt từ Tool 2 cho nhóm %s.", bf["embedded"], bf["topics"])
        except Exception as e:  # noqa: BLE001
            logger.warning("Không thể nhúng bổ sung đoạn thiếu vector khi khởi động: %s", e)
        logger.info("Khởi tạo Tool 1 trên PostgreSQL + pgvector (device=%s, keep=%d)...",
                    settings.E2E_EMBED_DEVICE, settings.EMBED_KEEP)
        self.retriever.prepare(settings.E2E_EMBED_DEVICE)

    def init_qa_store(self, assets):
        from dental_rag.config import BASE
        from dental_rag.embedding import Embedder
        from dental_rag.qa_store import QAStore, backfill_attrs

        # Mô hình nhúng base bge-m3 cho cache chạy trên CPU
        logger.info("Khởi tạo base-bge-m3 trên CPU cho Safe Semantic Cache...")
        cache_embedder = None
        base_path = assets.embed_path(BASE)
        if base_path.is_dir():
            cache_embedder = Embedder(base_path, device="cpu")

        def embed_fn(text: str, topics: list[str]):
            if not cache_embedder:
                return None
            vecs = cache_embedder.embed([text])
            return vecs[0], BASE

        self.qa_store = QAStore(
            conn=self.db_conn,
            embed_fn=embed_fn,
            pipeline_version=settings.PIPELINE_VERSION,
            threshold=0.95
        )
        try:
            updated = backfill_attrs(self.db_conn)
            if updated:
                logger.info("Đã cập nhật guard_tokens/intent (%s) cho %d câu hỏi cũ trong QAStore.",
                            "attrs-v2", updated)
        except Exception as e:  # noqa: BLE001
            logger.warning("Không thể backfill thuộc tính QAStore: %s", e)
        logger.info("Đã kích hoạt CSDL hỏi đáp trên PostgreSQL + pgvector.")

    def is_mock_requested(self) -> bool:
        return (
            os.getenv("MOCK_PIPELINE", "0") in ("1", "true", "True")
            or os.getenv("APP_MOCK_PIPELINE", "0") in ("1", "true", "True")
            or getattr(settings, "MOCK_PIPELINE", False)
        )

    def initialize(self):
        """Khởi tạo toàn bộ mô hình và pipeline."""
        if self.is_mock_requested():
            logger.info("Chế độ MOCK_PIPELINE được kích hoạt theo cấu hình. Khởi tạo mock pipeline.")
            self._init_mock()
            return

        try:
            from dental_rag.assets import Assets
            from dental_rag.config import DISEASE_GROUPS, SFT_DATA_NAME
            from dental_rag.llm import OllamaOrchestrator, ensure_ollama_model, system_prompts
            from dental_rag.pipeline import Pipeline
            from dental_rag.tool2 import Tool2

            work_dir = settings.WORK_DIR
            work_dir.mkdir(parents=True, exist_ok=True)

            logger.info("Kiểm tra Ollama tại %s...", settings.OLLAMA_URL)
            if not self.check_ollama():
                raise RuntimeError(f"không kết nối được Ollama tại {settings.OLLAMA_URL}: bật Ollama (phiên bản "
                                   "0.40.16 trở lên) hoặc sửa OLLAMA_URL trong .env")

            orchestrator_repo = f"{settings.ORCH_HF_USER}/{settings.ORCH_MODEL_NAME}"
            sft_data_repo = f"{settings.ORCH_HF_USER}/{SFT_DATA_NAME}"

            logger.info("Tải / Kiểm tra Assets (models, chunks, tokenizer) tại %s...", work_dir)
            self.assets = Assets(
                work=work_dir,
                embed_token=settings.HF_TOKEN,
                orch_token=settings.HF_TOKEN,
                orchestrator=orchestrator_repo,
                sft_data=sft_data_repo,
                groups=DISEASE_GROUPS,
                need_orchestrator=True,
                need_base=True,
                tokenizer_only=True
            )
            self.assets.download()

            # Kho tri thức + Tool 1 trên PostgreSQL + pgvector
            self.init_knowledge_db()

            # Khởi tạo LLM Orchestrator
            logger.info("Khởi tạo OllamaOrchestrator (%s)...", settings.OLLAMA_MODEL)
            client = ensure_ollama_model(
                name=settings.OLLAMA_MODEL,
                gguf_repo=settings.GGUF_REPO,
                gguf_file=settings.GGUF_FILE,
                token=settings.HF_TOKEN,
                work=work_dir,
                url=settings.OLLAMA_URL
            )
            self.llm = OllamaOrchestrator(
                client=client,
                model=settings.OLLAMA_MODEL,
                tokenizer_path=self.assets.orchestrator_path,
                num_ctx=settings.NUM_CTX,
                use_format=True
            )

            # Khởi tạo Tool 2
            tool2_cache_dir = work_dir / "tool2_cache"
            self.tool2 = Tool2(tool2_cache_dir, "extended")

            # Khởi tạo QAStore (Postgres pgvector)
            self.init_qa_store(self.assets)

            # Ghép thành Pipeline hoàn chỉnh
            prompts = system_prompts(self.assets)
            self.pipeline = Pipeline(
                llm=self.llm,
                retriever=self.retriever,
                tool2=self.tool2,
                systems=prompts,
                final_k=settings.FINAL_K,
                qa_store=self.qa_store,
                kb_ingestor=self.kb_ingestor,
            )

            self.is_ready = True
            logger.info("Khởi tạo Dental Agentic RAG Pipeline thành công 100%!")

        except (Exception, SystemExit) as e:  # Assets.download báo repo không đọc được bằng SystemExit
            # Không tự chuyển sang pipeline giả: câu trả lời giả dễ bị nhầm là câu trả lời của hệ thống.
            # Pipeline giả chỉ chạy khi được yêu cầu rõ (--mock hoặc MOCK_PIPELINE=1).
            self.init_error = f"{type(e).__name__}: {e}"
            logger.error("Không khởi tạo được pipeline thật: %s", self.init_error)
            raise RuntimeError(
                f"Không khởi tạo được pipeline thật ({self.init_error}). Sửa lỗi trên rồi chạy lại, hoặc chạy "
                "pipeline giả bằng `python web_app/run_app.py --mock`.") from e

    def _init_mock(self):
        """Pipeline giả phục vụ phát triển giao diện, chỉ chạy khi được yêu cầu rõ. Trace lưu kèm cờ mock."""
        self.mock_mode = True
        self.is_ready = True
        self.pipeline = MockPipeline()


pipeline_manager = PipelineManager()
