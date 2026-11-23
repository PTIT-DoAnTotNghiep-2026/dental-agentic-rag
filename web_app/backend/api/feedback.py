import json
import logging
from pathlib import Path
from fastapi import APIRouter
from ..core.settings import settings
from ..schemas.chat import FeedbackRequest

logger = logging.getLogger("dental_web.feedback")
router = APIRouter(prefix="/api/feedback", tags=["Feedback"])

FEEDBACK_FILE = settings.WORK_DIR / "user_feedback.jsonl"


@router.post("")
async def submit_feedback(req: FeedbackRequest):
    """Ghi nhận phản hồi 👍 / 👎 và góp ý của người dùng."""
    entry = {
        "request_id": req.request_id,
        "rating": req.rating,
        "comment": req.comment
    }
    try:
        FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(FEEDBACK_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        logger.info("Feedback saved: rating=%s, req_id=%s", req.rating, req.request_id)
        return {"success": True, "message": "Cảm ơn bạn đã gửi phản hồi!"}
    except Exception as e:
        logger.error("Error saving feedback: %s", e)
        return {"success": False, "error": str(e)}
