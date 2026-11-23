import asyncio
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import AsyncGenerator

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from .settings import settings

logger = logging.getLogger("dental_web.adapter")

# Hàng đợi tuần tự 1 worker: Đảm bảo GPU chỉ phục vụ 1 request Agentic RAG tại 1 thời điểm
_pipeline_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pipeline_worker")
_active_lock = threading.Lock()
_current_queue_depth = 0

DISCLAIMER_KEY = "Lưu ý:"


class Cancelled(Exception):
    """Ngoại lệ khi client đóng kết nối hoặc hủy request."""
    pass


def parse_final_response(text: str, used: list[dict], trace: dict) -> dict:
    """Tách câu trả lời thành: thân bài, phần lưu ý miễn trừ, và lời nhắc khám."""
    disclaimer_text = ""
    body_text = text
    if DISCLAIMER_KEY in text:
        parts = text.split(DISCLAIMER_KEY, 1)
        body_text = parts[0].strip()
        disclaimer_text = DISCLAIMER_KEY + " " + parts[1].strip()

    sources = []
    for p in used:
        sources.append({
            "id": p.get("id"),
            "tool": p.get("tool"),
            "group": p.get("group"),
            "lang": p.get("lang"),
            "src": p.get("src"),
            "title": p.get("title") or (p.get("text") or "").splitlines()[0][:100],
            "url": p.get("url"),
            "text": (p.get("text") or "")[:500],
        })

    timing_dict = trace.get("timing", {})
    latency_ms = round(timing_dict.get("total", 0) * 1000)

    return {
        "text": text,
        "answer": text,
        "body": body_text,
        "disclaimer": disclaimer_text,
        "sources": sources,
        "timing": timing_dict,
        "latency_ms": latency_ms,
        "outcome": trace.get("outcome"),
        "route": trace.get("route", {}),
        "checks": trace.get("checks", []),
        "post_check_notes": trace.get("post_check", []),
        "qa_store": trace.get("qa_store"),
    }


async def sse_event_stream(
    pipeline,
    question: str,
    request: Request,
    group_override: str | None = None
) -> AsyncGenerator[str, None]:
    """Phát luồng Server-Sent Events (SSE) theo các bước suy luận của Agent."""
    global _current_queue_depth

    # Kiểm tra quá tải hàng đợi
    if _current_queue_depth >= settings.MAX_QUEUE_SIZE:
        yield f"event: error\ndata: {json.dumps({'error': 'Hệ thống đang bận phục vụ các yêu cầu trước, vui lòng thử lại sau giây lát.'}, ensure_ascii=False)}\n\n"
        return

    loop = asyncio.get_running_loop()
    event_queue: asyncio.Queue = asyncio.Queue()
    cancelled_event = threading.Event()

    with _active_lock:
        _current_queue_depth += 1
        pos = _current_queue_depth

    # Báo vị trí hàng đợi
    await event_queue.put(("queued", {"position": pos, "message": "Đang xếp hàng chờ xử lý..." if pos > 1 else "Bắt đầu xử lý..."}))

    def emit(event_name: str, data: dict | None = None):
        if cancelled_event.is_set():
            raise Cancelled()
        loop.call_soon_threadsafe(event_queue.put_nowait, (event_name, data or {}))

    def run_worker():
        try:
            # Nếu người dùng chọn cố định 1 nhóm bệnh
            if group_override:
                # Có thể can thiệp nhẹ vào router/groups nếu cần
                pass

            t0 = time.perf_counter()
            text, used, trace = pipeline.run(question, emit=emit)
            final_data = parse_final_response(text, used, trace)
            emit("final", final_data)
        except Cancelled:
            logger.info("Pipeline cancelled by client disconnect")
        except Exception as e:
            logger.exception("Pipeline run error: %s", e)
            emit("error", {"error": f"Lỗi xử lý: {type(e).__name__}: {str(e)}", "message": str(e)})
        finally:
            loop.call_soon_threadsafe(event_queue.put_nowait, None)

    # Đưa tác vụ vào ThreadPoolExecutor (1 worker)
    task_future = loop.run_in_executor(_pipeline_executor, run_worker)

    try:
        while True:
            # Kiểm tra ngắt kết nối
            if await request.is_disconnected():
                cancelled_event.set()
                logger.info("Client disconnected, cancelling pipeline...")
                break

            try:
                # Chờ sự kiện mới tối đa 15 giây, nếu không có sự kiện thì gửi ping comment
                item = await asyncio.wait_for(event_queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue

            if item is None:
                break

            ev_name, ev_data = item
            yield f"event: {ev_name}\ndata: {json.dumps(ev_data, ensure_ascii=False)}\n\n"

    finally:
        with _active_lock:
            _current_queue_depth = max(0, _current_queue_depth - 1)
