"""Lịch sử chat của người dùng đang đăng nhập. Không bao giờ trả trace, outcome hay lỗi chi tiết."""

from fastapi import APIRouter, Depends, HTTPException

from ..core.auth import current_user
from ..core.jobs import is_pending, tone
from ..db import repository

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
    msgs = [{"id": m["id"], "role": m["role"], "content": m["content"], "created_at": m["created_at"],
             "tone": tone(m["outcome"])}
            for m in repository.messages(conversation_id, with_trace=False)]
    return {"id": str(conv["id"]), "title": conv["title"], "messages": msgs, "pending": is_pending(conversation_id)}


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, user: dict = Depends(current_user)):
    if not repository.soft_delete(conversation_id, user["id"]):
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
    return {"ok": True}
