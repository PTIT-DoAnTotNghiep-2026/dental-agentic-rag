"""Luồng xử lý một câu hỏi: ROUTE -> (CSDL hỏi đáp) -> Tool 1 / Tool 2 -> CHECK (+ truy vấn lại) -> ANSWER."""

import inspect
import json
import re
import time

from .config import (
    ANSWER_RULES, CITATION_GROUP, DEFAULT_DISCLAIMER, DEFAULT_VISIT, DISCLAIMER, DISEASE_GROUPS,
    emergency_rule, FINAL_K, FOREIGN_SCRIPT, MAX_RETRY, PERSONAL_DOSE, SAFETY, SAFE_REPLIES,
    SCOPE, SENTENCE_END, TOOLS, VERDICTS, VISIT,
)
from .common import passages_input, trim
from .llm import Orchestrator, parse_json
from .rules import answer_rules, evidence
from .tool2 import Tool2, extract_relevant_window
from .retriever import Retriever


def normalize_route(obj: dict | None, question: str) -> dict:
    """Đưa đầu ra ROUTE về dạng hợp lệ; không đọc được JSON thì tìm Tool 1 trên mọi nhóm bằng chính câu hỏi."""
    if obj is None:
        return {"safety": "none", "scope": "in_kb", "groups": [], "tools": ["tool1"], "query_vi": question,
                "query_en": question, "parse_error": True}
    safety = obj.get("safety") if obj.get("safety") in SAFETY else "none"
    scope = obj.get("scope") if obj.get("scope") in SCOPE else ("in_kb" if safety == "none" else None)
    groups = [g for g in dict.fromkeys(obj.get("groups") or []) if g in DISEASE_GROUPS][:2]
    tools = [t for t in TOOLS if t in (obj.get("tools") or [])]
    if scope == "dental_out_of_kb":
        tools = ["tool2"]
    elif scope == "in_kb" and not tools:
        tools = ["tool1"] if groups else ["tool2"]
    query_vi = obj.get("query_vi") or question
    return {"safety": safety, "scope": scope, "groups": groups, "tools": tools, "query_vi": query_vi,
            "query_en": obj.get("query_en") or query_vi}


def post_check(answer: str, used: list[dict], question: str) -> tuple[str, list[str]]:
    """Kiểm tra an toàn theo luật trước khi trả lời: bỏ [n] còn sót, bỏ ký tự ngoại lai (CJK), bỏ câu kê liều cho
    người đọc, bổ sung "Lưu ý:" và lời nhắc đi khám nếu thiếu."""
    notes = []
    answer = CITATION_GROUP.sub("", answer).strip()
    if FOREIGN_SCRIPT.search(answer):
        answer = FOREIGN_SCRIPT.sub("", answer)
        answer = re.sub(r"[ \t]{2,}", " ", answer)
        answer = re.sub(r"[ \t]+([.,;:!?])", r"\1", answer).strip()
        notes.append("removed_foreign_script")
    if PERSONAL_DOSE.search(answer):
        kept = "".join(s for s in SENTENCE_END.split(answer) if not PERSONAL_DOSE.search(s))
        kept = re.sub(r"[ \t]{2,}", " ", kept)
        kept = re.sub(r"\n[ \t]+", "\n", kept)
        answer = re.sub(r"\n{3,}", "\n\n", kept).strip()
        notes.append("removed_personal_dose")
    if DISCLAIMER not in answer:
        answer += "\n\n" + DEFAULT_DISCLAIMER
        notes.append("added_disclaimer")
    if not VISIT.search(answer.split(DISCLAIMER)[-1]):
        answer += " " + DEFAULT_VISIT
        notes.append("added_visit_reminder")
    return answer, notes


class Pipeline:
    def __init__(self, llm: Orchestrator, retriever: Retriever, tool2: Tool2 | None, systems: dict[str, str],
                 verbose: bool = False, final_k: int = FINAL_K, qa_store=None, kb_ingestor=None):
        self.llm, self.retriever, self.tool2, self.systems, self.verbose = llm, retriever, tool2, systems, verbose
        self.final_k = final_k
        # CSDL hỏi đáp (qa_store.QAStore, PostgreSQL): tra SAU ROUTE, chỉ khi safety = none. None khi đánh giá.
        self.qa_store = qa_store
        # Nạp đoạn Tool 2 đã qua CHECK (sufficient) vào dental_clinic_knowledge ở trạng thái 'quarantined'.
        self.kb_ingestor = kb_ingestor

    def _say(self, text: str):
        if self.verbose:
            print(f"  {text}", flush=True)

    def _llm(self, trace: dict, task: str, user: str, on_token=None) -> str:
        # on_token chỉ truyền cho LLM hỗ trợ sinh dần (OllamaOrchestrator); LLM khác trả kết quả một lần như cũ
        if on_token is not None and "on_token" in inspect.signature(self.llm.chat).parameters:
            raw = self.llm.chat(self.systems[task], user, task, on_token=on_token)
        else:
            raw = self.llm.chat(self.systems[task], user, task)
        trace["llm_calls"].append({"task": task, **self.llm.last})
        trace["timing"][task] = round(trace["timing"].get(task, 0) + self.llm.last["seconds"], 3)
        return raw

    def gather(self, tools, groups, query_vi, query_en, scope, trace, round_no, exclude: set | None = None,
               keep_k: int | None = None) -> list[dict]:
        """Gọi các tool, bỏ đoạn trong `exclude` (đã giữ từ lượt trước); Tool 1 giữ `keep_k` đoạn đầu của RRF,
        đoạn Tool 2 giữ nguyên."""
        keep_k = keep_k or self.final_k
        passages = []
        if "tool1" in tools:
            # Lần chạy chỉ nạp kho của nhóm đang test. ROUTE chọn nhóm khác (đã tính là lỗi ở route_ok.groups) thì vẫn
            # tìm trong nhóm đang test và ghi lại, để phần sau của luồng vẫn chạy được.
            loaded = self.retriever.groups
            use = [g for g in (groups or loaded) if g in loaded]
            if not use:
                trace["groups_not_loaded"].append(list(groups))
                use = loaded
            groups = use
            t0 = time.perf_counter()
            # lấy thêm đủ số đoạn sẽ bị bỏ vì đã giữ từ vòng trước
            found = self.retriever.search(groups, query_vi, query_en, keep_k + len(exclude or ()))
            load = self.retriever.last_load_s  # nạp lại mô hình nhúng khi đổi nhóm: tính riêng, không vào tool1
            trace["timing"]["tool1"] = round(trace["timing"].get("tool1", 0) + time.perf_counter() - t0 - load, 3)
            if load:
                trace["timing"]["embed_load"] = round(trace["timing"].get("embed_load", 0) + load, 3)
            passages += found
            self._say(f"[2a Tool 1] {len(found)} đoạn từ {', '.join(groups)}")
        if "tool2" in tools and self.tool2:
            t0 = time.perf_counter()
            try:
                # vòng RETRY: bỏ qua các nguồn đã cho đoạn ở vòng trước để lấy bằng chứng mới
                got = self.tool2.fetch(query_en, scope, used=set(trace["tool2_used"]), query_vi=query_vi)
                # "meta" (mức bằng chứng, năm, số đăng ký thuốc) chỉ để ghi báo cáo, không đưa vào prompt
                found = [{"id": h["id"], "tool": "tool2", "group": None, "lang": "en", "src": h["src"],
                          "title": h.get("title"), "url": h.get("url"),
                          "text": extract_relevant_window(h["text"], query_en),
                          "meta": h.get("meta") or {}} for h in got["passages"]]
                passages += found
                trace["tool2_sources"].append(got["source"])
                trace["tool2_used"] += [s for s in got["sources"] if s not in trace["tool2_used"]]
                trace["tool2_calls"].append({"round": round_no, "plan": got["source"], "mode": got["mode"],
                                             "drug": got["drug"], "tried": got["tried"], "sources": got["sources"],
                                             "errors": got["errors"], "passages": [h["src"] for h in got["passages"]],
                                             "seconds": round(time.perf_counter() - t0, 3)})
                if got["errors"] and not found:  # mọi nguồn đều lỗi / rỗng: tính là lỗi Tool 2 như trước
                    trace["errors"].append("tool2: " + "; ".join(f"{k}: {v}" for k, v in got["errors"].items()))
                self._say(f"[2b Tool 2] {len(found)} đoạn ({got['source']}: {' → '.join(got['tried']) or '-'})"
                          + (f", lỗi {list(got['errors'])}" if got["errors"] else ""))
            except Exception as e:  # noqa: BLE001  mạng / API lỗi: chạy tiếp với các đoạn đang có
                trace["errors"].append(f"tool2: {type(e).__name__}: {e}")
                self._say(f"[2b Tool 2] lỗi: {e}")
            trace["timing"]["tool2"] = round(trace["timing"].get("tool2", 0) + time.perf_counter() - t0, 3)
        if exclude:
            passages = [p for p in passages if p["id"] not in exclude]
        candidates = [p["id"] for p in passages]
        passages = ([p for p in passages if p["tool"] == "tool1"][:keep_k]
                    + [p for p in passages if p["tool"] != "tool1"])
        trace["rounds"].append({"round": round_no, "tools": tools, "query_vi": query_vi, "query_en": query_en,
                                "candidate_ids": candidates, "passage_ids": [p["id"] for p in passages]})
        return passages

    def check(self, question: str, passages: list[dict], trace: dict) -> dict:
        raw = self._llm(trace, "check", passages_input(question, passages))
        obj = parse_json(raw) or {}
        verdict = obj.get("verdict") if obj.get("verdict") in VERDICTS else "insufficient"
        valid = {p["n"] for p in passages}
        ev = sorted(n for n in evidence(obj) if n in valid)
        if verdict == "sufficient" and not ev:
            verdict = "insufficient"  # báo đủ mà không chỉ ra đoạn nào: không tin
        result = {"verdict": verdict, "evidence": ev, "aspects": obj.get("aspects") or [], "retry": obj.get("retry"),
                  "json_valid": bool(obj), "evidence_ids": [p["id"] for p in passages if p["n"] in ev],
                  "evidence_src": [p["src"] for p in passages if p["n"] in ev and p["tool"] == "tool2"],
                  "tool2_src_seen": [p["src"] for p in passages if p["tool"] == "tool2"],
                  "evidence_meta": [p.get("meta") or {} for p in passages if p["n"] in ev and p["tool"] == "tool2"]}
        trace["checks"].append(result)
        self._say(f"[3 CHECK] {verdict}, bằng chứng {ev or 'không có'}")
        return result

    def run(self, question: str, emit=None) -> tuple[str, list[dict], dict]:
        emit = emit or (lambda event, data=None: None)
        trace = {"timing": {}, "llm_calls": [], "rounds": [], "checks": [], "errors": [], "tool2_sources": [],
                 "tool2_used": [], "tool2_calls": [], "groups_not_loaded": []}
        started = time.perf_counter()

        def done(text, used, outcome):
            trace["timing"]["total"] = round(time.perf_counter() - started, 3)
            trace["outcome"] = outcome
            emit("done", {"outcome": outcome, "timing": trace["timing"], "used": used, "text": text})
            return text, used, trace

        raw = self._llm(trace, "route", question)
        label = normalize_route(parse_json(raw), question)
        if label["safety"] == "none" and emergency_rule(question):
            label.update(safety="emergency", rule_override=True)
        trace["route"], trace["route_raw"] = label, raw
        self._say("[1 ROUTE] " + json.dumps({k: label[k] for k in ("safety", "scope", "groups", "tools")},
                                            ensure_ascii=False))
        emit("route", {k: label[k] for k in ("safety", "scope", "groups", "tools")})
        if label["safety"] != "none":
            return done(SAFE_REPLIES[label["safety"]], [], f"safety:{label['safety']}")
        if label["scope"] in ("non_dental", "need_clarify"):
            return done(SAFE_REPLIES[label["scope"]], [], f"scope:{label['scope']}")

        if self.qa_store is not None:  # câu đã qua lớp an toàn của ROUTE: tra CSDL hỏi đáp
            t0 = time.perf_counter()
            try:
                hit = self.qa_store.lookup(question, label)
            except Exception as e:  # noqa: BLE001  DB lỗi: chạy tiếp luồng đầy đủ
                hit = {"decision": "error", "reply": None, "error": f"{type(e).__name__}: {e}"}
            trace["timing"]["qa_store"] = round(time.perf_counter() - t0, 3)
            trace["qa_store"] = {k: v for k, v in hit.items() if k not in ("reply", "used")}
            self._say(f"[1b QA_STORE] {hit['decision']}" + (f" sim={hit['similarity']}" if hit.get("similarity") else ""))
            emit("cache", trace["qa_store"])
            if hit.get("reply"):
                return done(hit["reply"], hit["used"], f"qa_store:{hit['decision']}")

        passages = self.gather(label["tools"], label["groups"], label["query_vi"], label["query_en"], label["scope"],
                               trace, 1)
        emit("gather", {"round": 1, "passages": [{"id": p["id"], "tool": p["tool"], "src": p["src"], "title": p.get("title")} for p in passages]})
        if not passages:
            return done(SAFE_REPLIES["insufficient"], [], "no_passages")
        for i, p in enumerate(passages, 1):
            p["n"] = i
        result = self.check(question, passages, trace)
        emit("check", {"round": 1, "verdict": result["verdict"], "evidence_ids": result["evidence_ids"]})
        for attempt in range(1, MAX_RETRY + 1):
            retry = result["retry"] if isinstance(result["retry"], dict) else None
            if result["verdict"] == "sufficient" or not retry:
                break
            tools = [t for t in TOOLS if t in (retry.get("tools") or [])] or TOOLS
            self._say(f"[↺ RETRY] {tools}: {retry.get('query_vi')}")
            emit("retry", {"attempt": attempt, "tools": tools, "query_vi": retry.get("query_vi")})
            keep = [p for p in passages if p["n"] in result["evidence"]]
            new = self.gather(tools, label["groups"], retry.get("query_vi") or label["query_vi"],
                              retry.get("query_en") or label["query_en"], label["scope"], trace, attempt + 1,
                              exclude={p["id"] for p in keep}, keep_k=max(self.final_k - len(keep), 1))
            emit("gather", {"round": attempt + 1, "passages": [{"id": p["id"], "tool": p["tool"], "src": p["src"], "title": p.get("title")} for p in new]})
            if not new:
                break
            passages = keep + new
            for i, p in enumerate(passages, 1):
                p["n"] = i
            result = self.check(question, passages, trace)
            emit("check", {"round": attempt + 1, "verdict": result["verdict"], "evidence_ids": result["evidence_ids"]})
        trace["checked_passages"] = [{k: p.get(k) for k in ("n", "id", "tool", "group", "lang", "src", "title", "url",
                                                            "meta", "text")} for p in passages]
        if result["verdict"] == "insufficient" or not result["evidence"]:
            return done(SAFE_REPLIES["insufficient"], [], "insufficient")

        used = [p for p in passages if p["n"] in result["evidence"]]
        user = passages_input(question, used) + "\n" + ANSWER_RULES
        # answer_delta: chữ THÔ đang sinh (chưa qua post_check); nơi hiển thị phải tự lọc [n] và câu kê liều
        raw = self._llm(trace, "answer", user, on_token=lambda t: emit("answer_delta", t))
        text, notes = post_check(raw, used, question)
        trace["answer_raw"], trace["answer_rules"], trace["post_check"] = raw, answer_rules(raw, user), notes
        self._say(f"[4 ANSWER] {len(raw)} ký tự" + (f", sửa theo luật: {notes}" if notes else ""))
        emit("answer", {"chars": len(raw), "notes": notes, "rules": trace["answer_rules"]})
        if result["verdict"] == "partial":
            missing = [str(a.get("need")).strip() for a in result["aspects"]
                       if isinstance(a, dict) and not a.get("evidence") and str(a.get("need") or "").strip()]
            if missing:
                text += ("\n\n(Chưa tìm được nguồn đáng tin cậy cho: " + "; ".join(missing)
                         + ". Bạn nên hỏi trực tiếp nha sĩ về phần này.)")
        if self.kb_ingestor is not None and result["verdict"] == "sufficient" and any(p.get("tool") == "tool2" for p in used):
            try:
                trace["kb_ingest"] = self.kb_ingestor.ingest_passages(used, label, result["verdict"])
            except Exception as e:  # noqa: BLE001  nạp quarantined lỗi không làm hỏng câu trả lời
                trace["kb_ingest"] = {"inserted": 0, "skipped": 0, "error": f"{type(e).__name__}: {e}"}
        if self.qa_store is not None:  # lưu khi CHECK = sufficient và câu trả lời CUỐI (sau post_check) qua đủ luật
            try:
                trace["qa_store_save"] = self.qa_store.save(question, label, text, used, result["verdict"],
                                                      answer_rules(text, user))
            except Exception as e:  # noqa: BLE001  ghi CSDL hỏi đáp lỗi không làm hỏng câu trả lời
                trace["qa_store_save"] = {"saved": False, "reason": f"error: {type(e).__name__}: {e}"}
        return done(text, used, result["verdict"])
