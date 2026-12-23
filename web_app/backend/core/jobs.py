"""Chạy pipeline cho một câu hỏi và lưu kết quả.

- Một luồng duy nhất chạy pipeline (GPU chỉ phục vụ một câu tại một thời điểm); tối đa MAX_QUEUE_SIZE câu cùng chờ.
- Việc chạy tách khỏi kết nối SSE: người dùng đóng tab thì pipeline vẫn chạy hết và lưu câu trả lời.
- SSE chỉ gửi tên bước đang chạy (`progress`), chữ của câu trả lời đang sinh (`delta` / `reset`, đã lọc bằng
  AnswerStream), câu trả lời cuối (`final`) và lỗi chung. Trace (route, đoạn tài liệu, verdict...) chỉ lưu vào DB cho
  trang quản trị, không bao giờ đi qua SSE.
"""

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..db import repository
from .answer_stream import AnswerStream
from .references import build_public_references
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


def build_trace(question: str, trace: dict, used: list[dict], mock: bool, qa_store_enabled: bool = False) -> dict:
    # qa_store_enabled: CSDL hỏi đáp có bật không, để trang admin phân biệt "không bật" với "câu này không qua bước tra"
    doc = {"mock": mock, "question": question, "qa_store_enabled": qa_store_enabled, **trace,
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


def _sec(t: dict, key: str) -> str:
    v = t.get(key)
    return f"{v:6.1f} s" if isinstance(v, (int, float)) else "       "


def summarize(question: str, trace: dict, used: list[dict], latency_ms: int, qa_enabled: bool) -> str:
    """Khối log nhiều dòng tóm tắt một câu trả lời: mỗi bước một dòng, thời gian căn phải."""
    t = trace.get("timing") or {}
    route = trace.get("route") or {}
    rows = []
    if trace.get("context_rewrite") and trace["context_rewrite"].get("applied"):
        rw = trace["context_rewrite"]
        rows.append(("ngữ cảnh", f"viết lại ({rw.get('turns_used', 0)} lượt) -> {str(rw.get('rewritten') or '')[:80]}",
                     _sec(t, "condense")))
    if route:
        rows.append(("route", f"an toàn {route.get('safety')} | {route.get('scope')} | "
                              f"nhóm {', '.join(route.get('groups') or []) or '-'} | {', '.join(route.get('tools') or []) or '-'}",
                     _sec(t, "route")))
    qa = trace.get("qa_store")
    if qa:
        sim = qa.get("similarity")
        text = str(qa.get("decision")) + (f" (độ giống {sim:.3f})" if isinstance(sim, (int, float)) else "")
        save = trace.get("qa_store_save")
        if save:
            text += f" -> {'đã lưu mục #' + str(save.get('entry_id')) if save.get('saved') else 'không lưu: ' + str(save.get('reason'))}"
    else:
        text = "không tra" if qa_enabled else "không bật"
    rows.append(("qa store", text, _sec(t, "qa_store")))
    checks = trace.get("checks") or []
    for i, r in enumerate(trace.get("rounds") or []):
        check = checks[i] if i < len(checks) else None
        rows.append((f"vòng {r.get('round')}", f"{', '.join(r.get('tools') or [])} | {len(r.get('candidate_ids') or [])} ứng viên, "
                                               f"giữ {len(r.get('passage_ids') or [])}",
                     _sec(t, "tool1") if i == 0 else "       "))
        if check:
            rows.append(("check", f"{check.get('verdict')} | bằng chứng: {len(check.get('evidence_ids') or [])} đoạn"
                                  + (" | yêu cầu tìm lại" if check.get("retry") else ""), _sec(t, "check") if i == 0 else "       "))
    rules = trace.get("answer_rules")
    if rules:
        ok = sum(1 for v in rules.values() if v is True)
        bad = [k for k, v in rules.items() if v is False]
        rows.append(("answer", f"luật {ok}/{len(rules)} đạt" + (f" | trượt: {', '.join(bad)}" if bad else "")
                               + f" | dùng {len(used)} đoạn", _sec(t, "answer")))
    for e in trace.get("errors") or []:
        rows.append(("lỗi", str(e)[:120], "       "))
    q = question if len(question) <= 70 else question[:67] + "..."
    head = f"Trả lời xong: {trace.get('outcome')} | {latency_ms / 1000:.1f} s | \"{q}\""
    width = max(len(r[1]) for r in rows) if rows else 0
    return "\n".join([head, *(f"    {k:<9} {v:<{width}}  {s}" for k, v, s in rows)])


def _run(pipeline, question: str, conversation_id: str, mock: bool, push, history: list[dict] | None = None) -> None:
    """Chạy trong luồng pipeline. `push(event, data)` không bao giờ ném lỗi kể cả khi người dùng đã ngắt."""
    try:
        push("progress", {"stage": "route"})
        started = time.perf_counter()

        stream = AnswerStream()
        effective_question = question
        rewrite = None
        if history:
            from dental_rag.context import condense_question
            if hasattr(pipeline, "condense") and callable(pipeline.condense):
                rewrite = pipeline.condense(question, history)
            else:
                rewrite = condense_question(question, history, getattr(pipeline, "llm", None))
            if rewrite and rewrite.get("applied"):
                effective_question = rewrite["rewritten"]

        def emit(event, data=None):
            if event in NEXT_STAGE:
                push("progress", {"stage": NEXT_STAGE[event]})
            elif event == "answer_delta" and isinstance(data, str):
                out = stream.feed(data)
                if out:
                    push(out[0], {"text": out[1]})

        try:
            text, used, trace = pipeline.run(effective_question, emit=emit)
        except Exception as e:  # noqa: BLE001  lỗi pipeline: lưu lại cho admin, báo lỗi chung cho người dùng
            logger.exception("pipeline lỗi")
            latency = round((time.perf_counter() - started) * 1000)
            message_id = repository.save_answer(conversation_id, GENERIC_ERROR, "error", latency,
                                                {"mock": mock, "question": question,
                                                 **({"context_rewrite": rewrite} if rewrite else {})},
                                                error=f"{type(e).__name__}: {e}")
            push("error", {"message": GENERIC_ERROR, "message_id": message_id})
            return
        if rewrite:
            trace["context_rewrite"] = rewrite
            if rewrite.get("seconds"):
                trace.setdefault("timing", {})["condense"] = rewrite["seconds"]
        latency = round((time.perf_counter() - started) * 1000)
        outcome = trace.get("outcome")
        enabled = getattr(pipeline, "qa_store", None) is not None
        logger.info(summarize(question, trace, used, latency, enabled))
        message_id = repository.save_answer(conversation_id, text, outcome, latency,
                                            build_trace(question, trace, used, mock, enabled))
        push("final", {
            "message_id": message_id,
            "content": text,
            "tone": tone(outcome),
            "references": build_public_references(used, outcome),
        })
    except Exception:  # noqa: BLE001  DB lỗi khi lưu: vẫn kết thúc luồng SSE
        logger.exception("không lưu được câu trả lời")
        push("error", {"message": GENERIC_ERROR})
    finally:
        with _lock:
            _pending.discard(conversation_id)
        release_reservation()
        push(None, None)


def submit(pipeline, question: str, conversation_id: str, mock: bool, history: list[dict] | None = None) -> asyncio.Queue:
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
    _executor.submit(_run, pipeline, question, conversation_id, mock, push, history)
    return events


def run_on_worker(fn, *args, **kwargs):
    """Chạy đồng bộ một tác vụ chạm GPU / retriever trên đúng luồng `pipeline_worker` để tránh tranh chấp VRAM & cache."""
    return _executor.submit(fn, *args, **kwargs).result()


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
