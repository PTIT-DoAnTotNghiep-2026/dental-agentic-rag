"""Chạy pipeline cho một câu hỏi và lưu kết quả.

- Một luồng duy nhất chạy pipeline (GPU chỉ phục vụ một câu tại một thời điểm); tối đa MAX_QUEUE_SIZE câu cùng chờ.
- Việc chạy tách khỏi kết nối SSE: người dùng đóng tab thì pipeline vẫn chạy hết và lưu câu trả lời.
- SSE chỉ gửi tên bước đang chạy (`progress`), câu trả lời (`final`) và lỗi chung. Trace (route, đoạn tài liệu,
  verdict...) chỉ lưu vào DB cho trang quản trị, không bao giờ đi qua SSE.
"""

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..db import repository
from .settings import settings

logger = logging.getLogger("dental_web.jobs")

GENERIC_ERROR = "Xin lỗi, hệ thống gặp lỗi khi xử lý câu hỏi này. Bạn vui lòng thử lại sau."
TRACE_LIMIT_BYTES = 1_000_000
PASSAGE_TEXT_LIMIT = 2000

# sự kiện nội bộ của pipeline -> bước sẽ chạy tiếp theo (hiện cho người dùng trong lúc chờ)
NEXT_STAGE = {"route": "search", "cache": "search", "retry": "search", "gather": "check", "check": "answer"}

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pipeline_worker")
_lock = threading.Lock()
_active = 0
_pending: set[str] = set()


class QueueFull(Exception):
    pass


def tone(outcome: str | None) -> str | None:
    """Cờ hiển thị duy nhất người dùng nhận được: câu trả lời bị chặn vì an toàn thì hiện kiểu cảnh báo."""
    return "warning" if outcome and outcome.startswith("safety:") else None


def is_pending(conversation_id: str) -> bool:
    with _lock:
        return str(conversation_id) in _pending


def reserve() -> int:
    """Giữ một chỗ trong hàng đợi; trả vị trí (1 = chạy ngay). Đầy thì QueueFull."""
    global _active
    with _lock:
        if _active >= settings.MAX_QUEUE_SIZE:
            raise QueueFull()
        _active += 1
        return _active


def release_reservation() -> None:
    global _active
    with _lock:
        _active = max(0, _active - 1)


def _jsonable(obj):
    if hasattr(obj, "item"):  # số numpy
        return obj.item()
    if isinstance(obj, (set, tuple)):
        return list(obj)
    return str(obj)


def build_trace(question: str, trace: dict, used: list[dict], mock: bool) -> dict:
    doc = {"mock": mock, "question": question, **trace,
           "used": [{k: p.get(k) for k in ("n", "id", "tool", "group", "lang", "src", "title", "url", "meta", "text")}
                    for p in used]}
    doc = json.loads(json.dumps(doc, ensure_ascii=False, default=_jsonable))
    if repository.trace_size(doc) > TRACE_LIMIT_BYTES:
        # quá lớn: bỏ đầu ra thô của LLM và cắt nội dung đoạn tài liệu, giữ nguyên cấu trúc để vẫn đọc được
        doc.pop("route_raw", None)
        doc.pop("answer_raw", None)
        for key in ("checked_passages", "used"):
            for p in doc.get(key) or []:
                if isinstance(p.get("text"), str) and len(p["text"]) > PASSAGE_TEXT_LIMIT:
                    p["text"] = p["text"][:PASSAGE_TEXT_LIMIT] + "…"
        doc["truncated"] = True
    return doc


def _run(pipeline, question: str, conversation_id: str, mock: bool, push) -> None:
    """Chạy trong luồng pipeline. `push(event, data)` không bao giờ ném lỗi kể cả khi người dùng đã ngắt."""
    try:
        push("progress", {"stage": "route"})
        started = time.perf_counter()

        def emit(event, data=None):
            if event in NEXT_STAGE:
                push("progress", {"stage": NEXT_STAGE[event]})

        try:
            text, used, trace = pipeline.run(question, emit=emit)
        except Exception as e:  # noqa: BLE001  lỗi pipeline: lưu lại cho admin, báo lỗi chung cho người dùng
            logger.exception("pipeline lỗi")
            latency = round((time.perf_counter() - started) * 1000)
            message_id = repository.save_answer(conversation_id, GENERIC_ERROR, "error", latency,
                                                {"mock": mock, "question": question},
                                                error=f"{type(e).__name__}: {e}")
            push("error", {"message": GENERIC_ERROR, "message_id": message_id})
            return
        latency = round((time.perf_counter() - started) * 1000)
        outcome = trace.get("outcome")
        message_id = repository.save_answer(conversation_id, text, outcome, latency,
                                            build_trace(question, trace, used, mock))
        push("final", {"message_id": message_id, "content": text, "tone": tone(outcome)})
    except Exception:  # noqa: BLE001  DB lỗi khi lưu: vẫn kết thúc luồng SSE
        logger.exception("không lưu được câu trả lời")
        push("error", {"message": GENERIC_ERROR})
    finally:
        with _lock:
            _pending.discard(conversation_id)
        release_reservation()
        push(None, None)


def submit(pipeline, question: str, conversation_id: str, mock: bool) -> asyncio.Queue:
    """Đưa câu hỏi vào hàng đợi (đã `reserve` trước). Trả hàng đợi sự kiện cho SSE; None báo hết."""
    loop = asyncio.get_running_loop()
    events: asyncio.Queue = asyncio.Queue()

    def push(event, data):
        try:
            loop.call_soon_threadsafe(events.put_nowait, None if event is None else (event, data))
        except RuntimeError:  # event loop đã đóng (server tắt)
            pass

    with _lock:
        _pending.add(conversation_id)
    _executor.submit(_run, pipeline, question, conversation_id, mock, push)
    return events


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
