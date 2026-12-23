"""Trang quản trị: hội thoại kèm trace, duyệt kho tri thức (KB Review) và giám sát / hiệu chỉnh QA Cache."""

from fastapi import APIRouter, Depends, HTTPException, Query

from dental_rag.config import DISEASE_GROUPS

from ..core import jobs
from ..core.auth import require_admin
from ..core.jobs import is_pending
from ..core.pipeline_manager import pipeline_manager
from ..db import repository
from ..schemas.chat import KbReviewRequest, QaEntryStatusRequest, QaLogFeedbackRequest

router = APIRouter(prefix="/api/admin", tags=["Admin"], dependencies=[Depends(require_admin)])


@router.get("/conversations")
def conversations(username: str | None = None, outcome: str | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    rows, total = repository.admin_conversations(username, outcome, limit, offset)
    return {"total": total, "items": [{**r, "id": str(r["id"])} for r in rows],
            "outcomes": repository.admin_outcomes()}


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: str):
    conv = repository.admin_conversation(conversation_id)
    if conv is None:
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
    msgs = []
    for m in repository.messages(conversation_id, with_trace=True):
        fb = {"rating": m["fb_rating"], "comment": m["fb_comment"]} if m.get("fb_rating") else None
        clean = {k: v for k, v in m.items() if k not in ("fb_rating", "fb_comment")}
        clean["feedback"] = fb
        msgs.append(clean)
    return {**conv, "id": str(conv["id"]), "pending": is_pending(conversation_id), "messages": msgs}


@router.get("/users")
def users():
    return repository.list_users()


# ---------------------------------------------------------------- quản trị kho tri thức (KB Review)

@router.get("/kb/queue")
def kb_queue(status: str = Query("quarantined", pattern="^(quarantined|active|retired|all)$"),
             origin: str = Query("api_ingested", pattern="^(api_ingested|curated|all)$"),
             limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    return repository.admin_kb_queue(status=status, origin=origin, limit=limit, offset=offset)


@router.post("/kb/review")
def kb_review(req: KbReviewRequest):
    topics = None
    if req.topics is not None:
        invalid = [t for t in req.topics if t not in DISEASE_GROUPS]
        if invalid:
            raise HTTPException(422, f"Nhóm bệnh không hợp lệ: {', '.join(invalid)}")
        topics = list(dict.fromkeys(req.topics))
    try:
        return jobs.run_on_worker(repository.admin_kb_review, req.chunk_id, req.action, topics,
                                  retriever=pipeline_manager.retriever)
    except KeyError:
        raise HTTPException(404, "Không tìm thấy đoạn tri thức")
    except ValueError as e:
        raise HTTPException(422, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@router.post("/kb/reembed")
def kb_reembed():
    if pipeline_manager.retriever is None or pipeline_manager.assets is None:
        raise HTTPException(503, "Chế độ mô phỏng không có mô hình nhúng thật để tạo vector")
    # Dùng chính LRU _embedder của retriever và chạy trên pipeline_worker để không nạp song song 2 BGE-M3 gây OOM GPU
    retriever = pipeline_manager.retriever
    return jobs.run_on_worker(repository.admin_kb_reembed, retriever, retriever._embedder)


# ---------------------------------------------------------------- giám sát & hiệu chỉnh QA Cache

@router.get("/qa-cache/stats")
def qa_cache_stats(decision: str | None = None, feedback: str | None = None,
                   limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    return repository.admin_qa_cache_stats(decision=decision, feedback=feedback, limit=limit, offset=offset)


@router.post("/qa-cache/logs/{log_id}/feedback")
def qa_log_feedback(log_id: int, req: QaLogFeedbackRequest):
    row = repository.admin_qa_log_feedback(log_id, req.feedback)
    if row is None:
        raise HTTPException(404, "Không tìm thấy dòng nhật ký QA Cache")
    return row


@router.post("/qa-cache/entries/{entry_id}/status")
def qa_entry_status(entry_id: int, req: QaEntryStatusRequest):
    row = repository.admin_qa_entry_status(entry_id, req.status)
    if row is None:
        raise HTTPException(404, "Không tìm thấy mục QA Cache")
    return row


@router.post("/qa-cache/expire")
def qa_expire():
    return {"expired": repository.expire_qa_entries()}
