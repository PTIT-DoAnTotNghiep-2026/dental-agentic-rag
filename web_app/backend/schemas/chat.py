from typing import Literal

from pydantic import BaseModel, Field


class Credentials(BaseModel):
    username: str = Field(..., max_length=64)
    password: str = Field(..., max_length=256)


class ChatRequest(BaseModel):
    question: str = Field(..., max_length=2000, description="Câu hỏi tư vấn nha khoa")
    conversation_id: str | None = Field(default=None, description="Cuộc trò chuyện đang mở; bỏ trống để tạo mới")


class FeedbackRequest(BaseModel):
    rating: Literal["helpful", "inaccurate"]
    comment: str | None = Field(default=None, max_length=500)


class KbReviewRequest(BaseModel):
    chunk_id: str = Field(..., min_length=1, max_length=255)
    action: Literal["approve", "retire"]
    topics: list[str] | None = None


class QaLogFeedbackRequest(BaseModel):
    feedback: Literal["correct", "wrong_match"] | None = None


class QaEntryStatusRequest(BaseModel):
    status: Literal["stale", "retired"]


class HealthResponse(BaseModel):
    status: str
    mock_mode: bool
    ollama_connected: bool
    ollama_model: str
    gpu_available: bool
    gpu_name: str | None = None
    vram_used_mb: float | None = None
    vram_total_mb: float | None = None
    db_connected: bool
