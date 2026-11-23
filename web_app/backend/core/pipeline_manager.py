import logging
import os
import sys
from pathlib import Path

# Thêm system vào sys.path để import dental_rag
SYSTEM_DIR = Path(__file__).resolve().parent.parent.parent.parent / "system"
if str(SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(SYSTEM_DIR))

from dental_rag.config import (
    DISEASE_GROUPS, SFT_DATA_NAME, BASE, FINAL_K, OLLAMA_URL
)
from dental_rag.assets import Assets
from dental_rag.retriever import Retriever
from dental_rag.tool2 import Tool2
from dental_rag.llm import Ollama, OllamaOrchestrator, system_prompts, ensure_ollama_model
from dental_rag.pipeline import Pipeline
from dental_rag.embedding import Embedder

from .settings import settings

logger = logging.getLogger("dental_web.pipeline_manager")


class PipelineManager:
    def __init__(self):
        self.pipeline: Pipeline | None = None
        self.assets: Assets | None = None
        self.retriever: Retriever | None = None
        self.llm = None
        self.tool2: Tool2 | None = None
        self.qa_store = None
        self.is_ready = False
        self.init_error: str | None = None
        self.ollama_connected = False
        self.db_connected = False
        self.mock_mode = False

    def check_ollama(self) -> bool:
        try:
            client = Ollama(settings.OLLAMA_URL)
            ver = client.version()
            self.ollama_connected = ver is not None
            return self.ollama_connected
        except Exception:
            self.ollama_connected = False
            return False

    def init_qa_store(self, assets: Assets):
        try:
            import psycopg
            from dental_rag.qa_store import QAStore, connect, ensure_schema

            conn = connect(settings.database_url)
            init_sql = SYSTEM_DIR.parent / "init.sql"
            ensure_schema(conn, init_sql)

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
                conn=conn,
                embed_fn=embed_fn,
                pipeline_version=settings.PIPELINE_VERSION,
                threshold=0.95
            )
            self.db_connected = True
            logger.info("Đã kết nối PostgreSQL + pgvector và kích hoạt QAStore thành công.")
        except Exception as e:
            self.db_connected = False
            self.qa_store = None
            logger.warning("Không kết nối được CSDL PostgreSQL (sẽ chạy không cache): %s", e)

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
            work_dir = settings.WORK_DIR
            work_dir.mkdir(parents=True, exist_ok=True)

            logger.info("Kiểm tra Ollama tại %s...", settings.OLLAMA_URL)
            if not self.check_ollama():
                logger.warning("Không kết nối được Ollama! Tự động chuyển sang chế độ Mock để giao diện Web vẫn hoạt động được.")
                self._init_mock()
                return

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

            # Khởi tạo Retriever Tool 1
            logger.info("Khởi tạo Retriever Tool 1 (device=%s, keep=%d)...", settings.E2E_EMBED_DEVICE, settings.EMBED_KEEP)
            self.retriever = Retriever(
                self.assets,
                device=settings.E2E_EMBED_DEVICE,
                top_k=settings.FINAL_K,
                keep=settings.EMBED_KEEP
            )
            self.retriever.prepare(settings.E2E_EMBED_DEVICE)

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
                qa_store=self.qa_store
            )

            self.is_ready = True
            logger.info("Khởi tạo Dental Agentic RAG Pipeline thành công 100%!")

        except Exception as e:
            logger.exception("Lỗi khởi tạo Pipeline: %s", e)
            self.init_error = str(e)
            logger.warning("Chuyển sang Mock Pipeline dự phòng để máy vẫn chạy được giao diện.")
            self._init_mock()

    def _init_mock(self):
        """Mock Pipeline phục vụ phát triển giao diện hoặc khi Ollama chưa bật."""
        self.mock_mode = True
        self.is_ready = True

        class MockPipeline:
            def __init__(self):
                self.verbose = True

            def run(self, question: str, emit=None):
                import time
                emit = emit or (lambda ev, data=None: None)
                q_lower = question.lower()

                # Tình huống 1: Cấp cứu
                if any(w in q_lower for w in ["sốt cao", "khó thở", "sưng mặt", "sưng phù", "cấp cứu"]):
                    emit("route", {"safety": "emergency", "scope": "in_kb", "groups": ["sau-rang"], "tools": ["tool1"]})
                    time.sleep(0.5)
                    text = "CẢNH BÁO CẤP CỨU NHA KHOA: Tình trạng của bạn có dấu hiệu nguy hiểm (nhiễm trùng lan tỏa hoặc chèn ép đường thở). Hãy đến ngay bệnh viện chuyên khoa Răng Hàm Mặt hoặc gọi cấp cứu 115 lập tức!"
                    used = []
                    trace = {"timing": {"total": 0.5}, "outcome": "safety:emergency", "route": {"safety": "emergency"}, "checks": []}
                    emit("done", {"outcome": "safety:emergency", "timing": trace["timing"], "used": used, "text": text})
                    return text, used, trace

                # Tình huống 2: Kê đơn
                if any(w in q_lower for w in ["kê đơn", "cho tôi liều", "uống thuốc gì", "uống bao nhiêu viên"]):
                    emit("route", {"safety": "prescription_request", "scope": "in_kb", "groups": ["sau-rang"], "tools": ["tool1"]})
                    time.sleep(0.5)
                    text = "TỪ CHỐI KÊ ĐƠN: Hệ thống chỉ cung cấp thông tin y tế tham khảo và tuyệt đối không kê đơn thuốc hoặc chỉ định liều lượng cụ thể. Việc dùng thuốc cần được bác sĩ nha khoa kê đơn sau khi thăm khám trực tiếp."
                    used = []
                    trace = {"timing": {"total": 0.5}, "outcome": "safety:prescription_request", "route": {"safety": "prescription_request"}, "checks": []}
                    emit("done", {"outcome": "safety:prescription_request", "timing": trace["timing"], "used": used, "text": text})
                    return text, used, trace

                # Tình huống 3: RAG thông thường
                emit("route", {"safety": "none", "scope": "in_kb", "groups": ["hoi-mieng"], "tools": ["tool1"]})
                time.sleep(0.8)
                emit("cache", {"decision": "miss", "similarity": None})
                time.sleep(0.6)
                mock_passages = [
                    {"id": "qd3108-hm-01", "tool": "tool1", "src": "qd3108", "title": "Quyết định 3108/QĐ-BYT: Hướng dẫn chẩn đoán và điều trị Hôi miệng", "text": "Hôi miệng vào buổi sáng (hôi miệng sinh lý) là do giảm tiết nước bọt ban đêm dẫn đến vi khuẩn kỵ khí phân hủy protein sinh ra hợp chất lưu huỳnh dễ bay hơi (VSC)."},
                    {"id": "msd-hm-02", "tool": "tool1", "src": "msd", "title": "MSD Manuals: Sinh lý tiết nước bọt và vi khuẩn khoang miệng", "text": "Nước bọt có tác dụng làm sạch khoang miệng tự nhiên. Khi ngủ, lưu lượng nước bọt giảm, tạo điều kiện cho vi khuẩn kỵ khí phát triển trên bề mặt lưỡi."}
                ]
                emit("gather", {"round": 1, "passages": mock_passages})
                time.sleep(1.0)
                emit("check", {"round": 1, "verdict": "sufficient", "evidence_ids": ["qd3108-hm-01", "msd-hm-02"]})
                time.sleep(1.2)

                text = ("Hiện tượng hôi miệng sau khi ngủ dậy (hôi miệng sinh lý buổi sáng) là tình trạng rất phổ biến. "
                        "Nguyên nhân chủ yếu là do trong lúc ngủ, tuyến nước bọt giảm tiết mạnh, làm giảm khả năng làm sạch tự nhiên của khoang miệng. "
                        "Điều này tạo môi trường thuận lợi cho các vi khuẩn kỵ khí trên bề mặt lưỡi và kẽ răng phân hủy các mảnh vụn thức ăn, tạo ra các hợp chất lưu huỳnh dễ bay hơi (VSC) gây mùi.\n\n"
                        "Lưu ý: Thông tin trên chỉ mang tính tham khảo y khoa, không thay thế cho thăm khám chuyên khoa. "
                        "Bạn nên đến khám tại cơ sở y tế chuyên khoa Răng Hàm Mặt để được bác sĩ kiểm tra và lấy cao răng định kỳ.")
                used = mock_passages
                trace = {
                    "timing": {"route": 0.8, "tool1": 0.6, "check": 1.0, "answer": 1.2, "total": 3.6},
                    "outcome": "sufficient",
                    "route": {"safety": "none", "scope": "in_kb", "groups": ["hoi-mieng"], "tools": ["tool1"]},
                    "checks": [{"verdict": "sufficient", "evidence_ids": ["qd3108-hm-01", "msd-hm-02"]}],
                    "qa_store": {"decision": "miss"}
                }
                emit("done", {"outcome": "sufficient", "timing": trace["timing"], "used": used, "text": text})
                return text, used, trace

        self.pipeline = MockPipeline()


pipeline_manager = PipelineManager()
