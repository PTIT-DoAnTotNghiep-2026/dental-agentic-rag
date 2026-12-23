"""Pipeline giả để phát triển giao diện khi không có GPU/Ollama. Trả trace cùng cấu trúc với
`dental_rag.pipeline.Pipeline.run` để trang quản trị hiển thị được; trace được đánh dấu `mock` khi lưu."""

import time

EMERGENCY_WORDS = ("sốt cao", "khó thở", "sưng mặt", "sưng phù", "cấp cứu")
PRESCRIPTION_WORDS = ("kê đơn", "cho tôi liều", "uống thuốc gì", "uống bao nhiêu viên")

EMERGENCY_REPLY = ("Các dấu hiệu bạn mô tả có thể là nhiễm trùng lan rộng, cần được xử trí ngay. Hãy đến cơ sở cấp "
                   "cứu hoặc khoa Răng Hàm Mặt gần nhất, hoặc gọi 115.")
PRESCRIPTION_REPLY = ("Hệ thống không kê đơn hay chỉ định liều thuốc. Việc dùng thuốc cần nha sĩ hoặc bác sĩ chỉ định "
                      "sau khi khám trực tiếp.")

PASSAGES = [
    {"n": 1, "id": "qd3108-hoi-mieng#004", "tool": "tool1", "group": "hoi-mieng", "lang": "vi", "src": "qd3108",
     "title": "Quyết định 3108/QĐ-BYT: Hôi miệng", "url": None, "meta": {},
     "text": "Hôi miệng buổi sáng là hôi miệng sinh lý, do lượng nước bọt giảm khi ngủ, vi khuẩn kỵ khí phân hủy "
             "protein tạo hợp chất lưu huỳnh dễ bay hơi."},
    {"n": 2, "id": "msd-hoi-mieng#002", "tool": "tool1", "group": "hoi-mieng", "lang": "vi", "src": "msd",
     "title": "Cẩm nang MSD: Hơi thở có mùi", "url": None, "meta": {},
     "text": "Nước bọt làm sạch khoang miệng; khi ngủ lưu lượng nước bọt giảm nên vi khuẩn trên lưng lưỡi phát triển."},
    {"n": 3, "id": "pmid-31234567#a1b2", "tool": "tool2", "group": None, "lang": "en", "src": "europepmc",
     "title": None, "url": None, "meta": {"year": 2019, "evidence_level": "review"},
     "text": "Morning halitosis is physiological and resolves after oral hygiene and food intake."},
]

ANSWER = ("Hôi miệng sau khi ngủ dậy thường là hôi miệng sinh lý. Khi ngủ, tuyến nước bọt tiết ít đi nên khoang miệng "
          "không được làm sạch tự nhiên; vi khuẩn trên lưng lưỡi và kẽ răng phân hủy cặn thức ăn, sinh ra các hợp chất "
          "lưu huỳnh gây mùi. Mùi thường hết sau khi chải răng, cạo lưỡi và ăn uống.\n\n"
          "Lưu ý: Thông tin chỉ mang tính tham khảo, không thay thế việc thăm khám. Nếu hôi miệng kéo dài cả ngày, "
          "bạn nên đi khám nha khoa.")


def _base_trace() -> dict:
    return {"timing": {}, "llm_calls": [], "rounds": [], "checks": [], "errors": [], "tool2_sources": [],
            "tool2_used": [], "tool2_calls": [], "groups_not_loaded": []}


class MockPipeline:
    verbose = False

    def condense(self, question: str, history: list[dict] | None) -> dict:
        from dental_rag.context import needs_context
        if not needs_context(question, history):
            return {"applied": False, "original": question, "rewritten": question, "turns_used": 0, "seconds": 0.0}
        prev_q = next((m["content"] for m in reversed(history or []) if m.get("role") == "user"), "")
        rewritten = f"{question.rstrip('?')} (liên quan tới: {prev_q[:80]})?" if prev_q else question
        return {"applied": rewritten != question, "original": question, "rewritten": rewritten,
                "turns_used": sum(1 for m in (history or []) if m.get("role") == "user"), "seconds": 0.05}

    def run(self, question: str, emit=None):
        emit = emit or (lambda event, data=None: None)
        q = question.lower()
        trace = _base_trace()
        started = time.perf_counter()

        def llm(task, seconds):
            time.sleep(seconds)
            trace["llm_calls"].append({"task": task, "seconds": seconds, "prompt_tokens": 900, "output_tokens": 120})
            trace["timing"][task] = round(trace["timing"].get(task, 0) + seconds, 3)

        def finish(text, used, outcome):
            trace["timing"]["total"] = round(time.perf_counter() - started, 3)
            trace["outcome"] = outcome
            emit("done", {"outcome": outcome})
            return text, used, trace

        safety = ("emergency" if any(w in q for w in EMERGENCY_WORDS)
                  else "prescription_request" if any(w in q for w in PRESCRIPTION_WORDS) else "none")
        llm("route", 0.6)
        trace["route"] = {"safety": safety, "scope": "in_kb", "groups": ["hoi-mieng"], "tools": ["tool1", "tool2"],
                          "query_vi": "nguyên nhân hôi miệng buổi sáng", "query_en": "morning halitosis causes"}
        trace["route_raw"] = '{"safety": "%s", "scope": "in_kb"}' % safety
        emit("route", trace["route"])
        if safety == "emergency":
            return finish(EMERGENCY_REPLY, [], "safety:emergency")
        if safety == "prescription_request":
            return finish(PRESCRIPTION_REPLY, [], "safety:prescription_request")

        trace["qa_store"] = {"decision": "miss", "similarity": None}
        emit("cache", trace["qa_store"])
        time.sleep(0.5)
        trace["timing"]["tool1"], trace["timing"]["tool2"] = 0.31, 0.84
        trace["tool2_sources"].append("europepmc")
        trace["tool2_used"].append("europepmc")
        trace["tool2_calls"].append({"round": 1, "plan": "europepmc", "mode": "extended", "drug": None,
                                     "tried": ["europepmc"], "sources": ["europepmc"], "errors": {},
                                     "passages": ["europepmc"], "seconds": 0.84})
        trace["rounds"].append({"round": 1, "tools": ["tool1", "tool2"], "query_vi": trace["route"]["query_vi"],
                                "query_en": trace["route"]["query_en"],
                                "candidate_ids": [p["id"] for p in PASSAGES], "passage_ids": [p["id"] for p in PASSAGES]})
        emit("gather", {"round": 1})
        llm("check", 0.9)
        check = {"verdict": "sufficient", "evidence": [1, 2], "json_valid": True,
                 "aspects": [{"need": "nguyên nhân hôi miệng buổi sáng", "evidence": [1, 2]}], "retry": None,
                 "evidence_ids": [PASSAGES[0]["id"], PASSAGES[1]["id"]], "evidence_src": [],
                 "tool2_src_seen": ["europepmc"], "evidence_meta": []}
        trace["checks"].append(check)
        emit("check", {"round": 1, "verdict": "sufficient"})
        trace["checked_passages"] = PASSAGES
        # sinh dần như Ollama: mỗi mẩu vài ký tự, tổng khoảng 1,2 s
        pieces = [ANSWER[i:i + 4] for i in range(0, len(ANSWER), 4)]
        for piece in pieces:
            emit("answer_delta", piece)
            time.sleep(1.2 / len(pieces))
        llm("answer", 0)
        trace["answer_raw"] = ANSWER
        trace["answer_rules"] = {"all_pass": True}
        trace["post_check"] = []
        emit("answer", {})
        return finish(ANSWER, PASSAGES[:2], "sufficient")
