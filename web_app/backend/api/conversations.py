"""Lịch sử chat của người dùng đang đăng nhập. Không bao giờ trả trace, outcome hay lỗi chi tiết."""

from fastapi import APIRouter, Depends, HTTPException

from ..core.auth import current_user
from ..core.jobs import is_pending, tone
from ..core.references import build_public_references
from ..db import repository
from ..schemas.chat import FeedbackRequest

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])


@router.get("")
def list_conversations(user: dict = Depends(current_user)):
    return [{"id": str(c["id"]), "title": c["title"], "updated_at": c["updated_at"]}
            for c in repository.list_conversations(user["id"])]


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str, user: dict = Depends(current_user)):
    conv = repository.own_conversation(conversation_id, user["id"])
    if conv is None:
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
    msgs = []
    for m in repository.messages(conversation_id, with_trace=False):
        item = {
            "id": m["id"],
            "role": m["role"],
            "content": m["content"],
            "created_at": m["created_at"],
            "tone": tone(m["outcome"]),
        }
        if m["role"] == "assistant":
            item["references"] = build_public_references(m.get("used_passages"), m["outcome"])
            item["feedback"] = ({"rating": m["fb_rating"], "comment": m["fb_comment"]}
                                if m.get("fb_rating") else None)
        msgs.append(item)
    return {"id": str(conv["id"]), "title": conv["title"], "messages": msgs, "pending": is_pending(conversation_id)}


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, user: dict = Depends(current_user)):
    if not repository.soft_delete(conversation_id, user["id"]):
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
    return {"ok": True}


@router.put("/messages/{message_id}/feedback")
def set_feedback(message_id: int, req: FeedbackRequest, user: dict = Depends(current_user)):
    row = repository.upsert_feedback(message_id, user["id"], req.rating, req.comment)
    if row is None:
        raise HTTPException(404, "Không tìm thấy câu trả lời")
    return row


@router.delete("/messages/{message_id}/feedback")
def clear_feedback(message_id: int, user: dict = Depends(current_user)):
    if not repository.delete_feedback(message_id, user["id"]):
        raise HTTPException(404, "Chưa có đánh giá cho câu trả lời này")
    return {"ok": True}
