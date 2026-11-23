from typing import Any
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    question: str | None = Field(default=None, description="Câu hỏi tư vấn nha khoa")
    query: str | None = Field(default=None, description="Tương đương question")
    conversation_id: str | None = Field(default=None, description="Mã phiên hội thoại (tùy chọn)")
    group_override: str | None = Field(default=None, description="Chỉ định nhóm bệnh cố định (nếu muốn)")
    topic_override: str | None = Field(default=None, description="Tương đương group_override")
    mode: str | None = Field(default="expert", description="Chế độ hiển thị: standard hoặc expert")

    @property
    def effective_question(self) -> str:
        q = (self.question or self.query or "").strip()
        if not q:
            raise ValueError("Cần cung cấp question hoặc query không rỗng")
        return q

    @property
    def effective_group(self) -> str | None:
        return self.group_override or self.topic_override


class SourceItem(BaseModel):
    id: str
    tool: str
    src: str
    title: str | None = None
    url: str | None = None
    text: str | None = None
    lang: str | None = None


class FeedbackRequest(BaseModel):
    message_id: str | None = None
    request_id: str | int | None = None
    query: str | None = None
    rating: int = Field(default=1, description="Đánh giá sao hoặc 1/-1")
    helpful: bool | None = None
    comment: str | None = None


class HealthResponse(BaseModel):
    status: str
    ollama_connected: bool
    ollama_model: str
    gpu_available: bool
    gpu_name: str | None = None
    vram_used_mb: float | None = None
    vram_total_mb: float | None = None
    db_connected: bool
