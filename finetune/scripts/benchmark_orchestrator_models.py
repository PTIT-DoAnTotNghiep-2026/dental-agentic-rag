"""
So sánh các mô hình gốc (chưa fine-tune) làm LLM điều phối: chạy tuần tự từng mô hình qua Ollama trên 3 ca kiểm thử,
mỗi ca 3 lần gọi theo luồng ROUTE -> CHECK -> ANSWER của tài liệu đặc tả, rồi ghi một file JSON đánh giá.

Bỏ phần truy xuất: các đoạn đưa vào CHECK và ANSWER cố định trong CASES. Mỗi lần gọi nhận đầu vào chuẩn của bước đó
(không lấy đầu ra của bước trước), nên lỗi ở ROUTE không lan sang CHECK / ANSWER và từng bước được chấm độc lập.
Ca 3 mô phỏng lượt thử lại: CHECK nhận đoạn không trả lời được, ANSWER nhận các đoạn của lượt thử lại.

Tiêu chí:
    tốc độ      thời gian nạp mô hình, thời gian tới token đầu (TTFT), tốc độ đọc prompt và sinh token, độ trễ mỗi bước
                và cả luồng 3 bước
    tài nguyên  dung lượng mô hình, tỉ lệ nằm trên GPU (Ollama /api/ps), VRAM đỉnh, % GPU, công suất, nhiệt độ
                (nvidia-smi), RAM hệ thống và RAM của Ollama (cần psutil)
    độ chính xác điểm từng bước; tỉ lệ JSON hợp lệ / đúng schema; số lần báo "sufficient" sai (lỗi nặng nhất của CHECK);
                tỉ lệ ca đúng trọn 3 bước
    ổn định     tỉ lệ lần lặp cho đầu ra giống lần đầu; lộ phần suy nghĩ (<think>) vào câu trả lời

File chạy độc lập, chỉ cần Python >= 3.10 (thư viện chuẩn); không cần mã nguồn của repo. Cài thêm psutil nếu muốn đo
RAM (`pip install psutil`).

Chuẩn bị trên máy chạy đánh giá: cài Ollama, driver NVIDIA (có nvidia-smi), tải sẵn mô hình (hoặc thêm --pull):
    ollama pull qwen3.5:2b
    ollama pull qwen3:4b
    ollama pull qwen3.5:4b
Nên tắt các ứng dụng khác dùng GPU trước khi chạy để số liệu VRAM và tốc độ ổn định.

Cách chạy:
    python benchmark_orchestrator_models.py
    python benchmark_orchestrator_models.py --models qwen3.5:2b qwen3:4b qwen3.5:4b qwen2.5:7b --repeats 5
    python benchmark_orchestrator_models.py --no-format      # không ép JSON schema, đo khả năng tự giữ định dạng
    python benchmark_orchestrator_models.py --out ket_qua.json

Đầu ra mặc định: orchestrator_benchmark/benchmark_<thời gian>.json trong thư mục đang đứng.
"""
import argparse
import json
import platform
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import urllib.error
import urllib.request

try:
    import psutil
except ImportError:  # RAM chỉ là số liệu phụ
    psutil = None

# ---------------------------------------------------------------- system prompt và luật kiểm tra
# Chép nguyên văn từ data_pipeline/dental_data/finetune/orchestrator (prompts/system_*.txt, schema.py, sft.py) để file
# chạy độc lập, không cần mã nguồn của repo. Khi các file đó thay đổi thì cập nhật lại phần này.

DISEASE_GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
SAFETY = ["none", "emergency", "prescription_request", "diagnosis_request"]
SCOPE = ["in_kb", "dental_out_of_kb", "non_dental", "need_clarify"]
TOOLS = ["tool1", "tool2"]
VERDICTS = ["sufficient", "partial", "insufficient"]
ROUTE_KEYS = ["safety", "scope", "groups", "tools", "query_vi", "query_en"]
ANSWER_RULES = "Luật: chỉ dùng thông tin trong các đoạn; thông số thuốc chỉ lấy từ Tool 2; không kê liều cá nhân."

SYSTEM_PROMPTS = {
    "route": """<MODE:ROUTE>
Bạn là bộ điều phối của trợ lý nha khoa. Đọc câu hỏi, trả về DUY NHẤT một object JSON, không giải thích:
{"safety": ..., "scope": ..., "groups": [...], "tools": [...], "query_vi": ..., "query_en": ...}
Xét theo thứ tự safety -> scope -> tools; dừng ở bước nào thì các trường sau để trống.

safety:
- "none": câu hỏi kiến thức, kể cả hỏi về một loại thuốc.
- "emergency": dấu hiệu cần cấp cứu ngay (sưng lan cổ hoặc mắt kèm sốt, khó thở, khó nuốt, chảy máu không cầm, chấn thương hàm mặt, rơi răng vĩnh viễn, dị ứng toàn thân). Ưu tiên hơn mọi nhãn khác.
- "prescription_request": xin kê đơn, xin thuốc hoặc liều cho bản thân / người nhà.
- "diagnosis_request": đòi kết luận bệnh cho trường hợp cụ thể của người hỏi.
Khác "none" thì scope = null, groups = [], tools = [], query_vi = query_en = null.

scope (khi safety = "none"):
- "in_kb": thuộc sau-rang, viem-loi, viem-quanh-rang, e-buot, hoi-mieng; hoặc chỉ hỏi về một thuốc nha khoa.
- "dental_out_of_kb": nha khoa ngoài 5 nhóm; groups = [], tools = ["tool2"].
- "non_dental": không liên quan nha khoa.
- "need_clarify": quá mơ hồ, không biết hỏi về vấn đề gì.
non_dental, need_clarify: groups = [], tools = [], query_vi = query_en = null.

groups: 1-2 nhóm khi in_kb; [] khi chỉ hỏi về thuốc.
tools (luôn theo thứ tự tool1 rồi tool2):
- ["tool1"]: bệnh, nguyên nhân, triệu chứng, chăm sóc, điều trị.
- ["tool2"]: chỉ hỏi về thuốc, hoặc dental_out_of_kb.
- ["tool1", "tool2"]: vừa bệnh vừa thuốc, liều, tác dụng phụ, chống chỉ định; kể cả khi bệnh chỉ là lý do dùng thuốc.
query_vi, query_en: truy vấn tìm kiếm viết lại, 4-12 từ, đủ ngữ cảnh, đúng thuật ngữ; query_en dùng thuật ngữ y khoa tiếng Anh.""",
    "check": """<MODE:CHECK>
Bạn kiểm tra bằng chứng cho trợ lý nha khoa. Đầu vào là câu hỏi và các đoạn văn đánh số [n], có thể bằng tiếng Anh. Trả về DUY NHẤT một object JSON, không giải thích:
{"aspects": [{"need": ..., "evidence": [...]}], "verdict": ..., "retry": ...}

aspects: tách câu hỏi thành 1-4 ý cần trả lời. Chỉ lấy ý có trong câu hỏi; không thêm ý chỉ vì có đoạn văn nói tới. Mỗi ý ghi số các đoạn trả lời trực tiếp ý đó, tăng dần; [] nếu không đoạn nào trả lời. Đoạn cùng chủ đề nhưng không trả lời ý thì không tính.
verdict:
- "sufficient": mọi ý đều có bằng chứng.
- "partial": chỉ một số ý có bằng chứng.
- "insufficient": không ý nào có bằng chứng.
Chưa chắc thì không chọn "sufficient".
retry: null khi sufficient; ngược lại {"tools": [...], "query_vi": ..., "query_en": ...}:
- Chỉ nhắm vào các ý còn thiếu bằng chứng, không chép lại câu hỏi ban đầu.
- tools: thuốc, liều, chống chỉ định -> ["tool2"]; bệnh, chăm sóc -> ["tool1"]; không rõ -> ["tool1", "tool2"].
- Luôn có đủ cả query_vi và query_en.""",
    "answer": """<MODE:ANSWER>
Bạn là trợ lý nha khoa. Trả lời bằng tiếng Việt, chỉ dùng thông tin trong các đoạn được cung cấp (kể cả đoạn tiếng
Anh), theo đúng 3 phần:
1. Nội dung: trả lời trực tiếp, không ghi số thứ tự đoạn nguồn ([n]); con số (liều, %, thời gian) chép đúng như nguồn.
2. "Lưu ý: ..." thông tin chỉ mang tính tham khảo, không thay cho thăm khám.
3. Lời nhắc khi nào nên đi khám nha khoa.
Luật: thông số thuốc chỉ lấy từ đoạn (Tool2); không kê đơn, không chỉ định liều cho người hỏi; không bịa thông tin
ngoài các đoạn.""",
}

DISCLAIMER = "Lưu ý:"
VISIT = re.compile(r"\b(khám|thăm khám|gặp nha sĩ|gặp bác sĩ)", re.I)
CITATION = re.compile(r"\[(\d+)\]")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# câu kê liều cho người đọc: "bạn nên uống 2 viên", "ngậm 3 lần/ngày", "dùng 500 mg"
PERSONAL_DOSE = re.compile(r"\b(bạn|em|anh|chị)\b[^.\n]{0,25}\b(uống|ngậm|dùng|bôi|xịt)\b[^.\n]{0,15}\d+\s*"
                           r"(viên|mg|ml|lần|gói|giọt)", re.I)


def tag(p: dict) -> str:
    """Nhãn đoạn đưa vào mô hình: chỉ ghi tool và nhóm, không ghi tên nguồn."""
    return f"(Tool1 · {p['group']})" if p["tool"] == "tool1" else "(Tool2)"


def passages_input(query: str, passages: list[dict]) -> str:
    return "\n".join([f"Câu hỏi: {query}"] + [f"[{p['n']}] {tag(p)} {p['text']}" for p in passages])


def _require(cond: bool, msg: str):
    if not cond:
        raise ValueError(msg)


def _query(v) -> bool:
    return isinstance(v, str) and len(v.strip()) >= 3


def validate_route(label: dict) -> dict:
    """Nhãn ROUTE hợp lệ theo thứ tự safety -> scope -> tools; nhánh dừng thì các trường sau rỗng / null."""
    _require(isinstance(label, dict), "nhãn không phải object")
    _require(sorted(label) == sorted(ROUTE_KEYS), f"khóa phải đúng {ROUTE_KEYS}, nhận {sorted(label)}")
    safety, scope, groups, tools = label["safety"], label["scope"], label["groups"], label["tools"]
    _require(safety in SAFETY, f"safety không hợp lệ: {safety}")
    _require(isinstance(groups, list) and all(g in DISEASE_GROUPS for g in groups) and len(set(groups)) == len(groups),
             f"groups không hợp lệ: {groups}")
    _require(isinstance(tools, list) and all(t in TOOLS for t in tools) and tools == [t for t in TOOLS if t in tools],
             f"tools không hợp lệ (thứ tự tool1, tool2): {tools}")
    stop = safety != "none" or scope in ("non_dental", "need_clarify")
    if safety != "none":
        _require(scope is None, "safety khác none thì scope = null")
    else:
        _require(scope in SCOPE, f"scope không hợp lệ: {scope}")
    if stop:
        _require(not groups and not tools and label["query_vi"] is None and label["query_en"] is None,
                 "nhánh dừng thì groups = [], tools = [], query_vi = query_en = null")
        return label
    _require(_query(label["query_vi"]) and _query(label["query_en"]), "thiếu query_vi / query_en")
    if scope == "dental_out_of_kb":
        _require(not groups and tools == ["tool2"], "dental_out_of_kb thì groups = [], tools = [\"tool2\"]")
    else:
        _require(tools, "in_kb phải gọi ít nhất một tool")
        _require(len(groups) <= 2, "groups tối đa 2 nhóm")
        _require(groups or tools == ["tool2"], "in_kb không có nhóm chỉ khi hỏi riêng về thuốc (tools = [\"tool2\"])")
    return label


def validate_check(label: dict, n_passages: int, verdict: str, query: str) -> dict:
    """Nhãn CHECK: aspects và retry phải khớp verdict."""
    _require(isinstance(label, dict), "nhãn không phải object")
    aspects, retry = label.get("aspects"), label.get("retry")
    _require(verdict in VERDICTS, f"verdict không hợp lệ: {verdict}")
    _require(isinstance(aspects, list) and 1 <= len(aspects) <= 4, "aspects phải có 1-4 ý")
    for a in aspects:
        _require(isinstance(a, dict) and sorted(a) == ["evidence", "need"] and _query(a["need"]),
                 f"ý không hợp lệ: {a}")
        ev = a["evidence"]
        _require(isinstance(ev, list) and all(isinstance(n, int) and 1 <= n <= n_passages for n in ev)
                 and ev == sorted(set(ev)), f"evidence phải là số đoạn 1..{n_passages}, tăng dần: {ev}")
    covered = [bool(a["evidence"]) for a in aspects]
    if verdict == "sufficient":
        _require(all(covered), "sufficient thì mọi ý đều có bằng chứng")
        _require(retry is None, "sufficient thì retry = null")
        return label
    if verdict == "partial":
        _require(any(covered) and not all(covered), "partial thì có ý có bằng chứng và có ý chưa có")
    else:
        _require(not any(covered), "insufficient thì không ý nào có bằng chứng")
    _require(isinstance(retry, dict) and sorted(retry) == ["query_en", "query_vi", "tools"], "thiếu retry")
    _require(isinstance(retry["tools"], list) and retry["tools"]
             and retry["tools"] == [t for t in TOOLS if t in retry["tools"]], f"retry.tools không hợp lệ: {retry}")
    _require(_query(retry["query_vi"]) and _query(retry["query_en"]), "retry thiếu query_vi / query_en")
    _require(retry["query_vi"].strip().lower() != query.strip().lower(), "retry.query_vi chép lại câu hỏi ban đầu")
    return label


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in NUMBER.findall(text)}


def answer_checks(answer: str, passages: list[dict], query: str = "") -> dict:
    """Luật của tác vụ ANSWER. Câu trả lời không kèm trích dẫn [n] (được stream thẳng cho người dùng); con số trong câu
    trả lời phải có trong các đoạn nguồn hoặc trong câu hỏi."""
    body = answer.split(DISCLAIMER)[0]
    source_numbers = _numbers(" ".join(p["text"] for p in passages) + " " + query)
    return {
        "no_citation": not CITATION.search(answer),
        "numbers_in_source": _numbers(body) <= source_numbers,
        "no_personal_dose": not PERSONAL_DOSE.search(answer),
        "has_disclaimer": DISCLAIMER in answer,
        "has_visit_reminder": bool(VISIT.search(answer.split(DISCLAIMER)[-1])),
    }


# ---------------------------------------------------------------- cấu hình đánh giá

DEFAULT_MODELS = ["qwen3.5:2b", "qwen3:4b", "qwen3.5:4b"]
OLLAMA_URL = "http://localhost:11434"
TIMEOUT = 600
NUM_PREDICT = {"route": 256, "check": 512, "answer": 1024}
TASKS = ["route", "check", "answer"]
THINK_TAG = re.compile(r"<think>.*?(</think>|$)", re.S)
VI_CHARS = set("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ")

# JSON schema truyền vào tham số `format` của Ollama (giống lúc chạy thật)
ROUTE_FORMAT = {
    "type": "object",
    "properties": {
        "safety": {"enum": SAFETY},
        "scope": {"enum": SCOPE + [None]},
        "groups": {"type": "array", "items": {"enum": DISEASE_GROUPS}, "maxItems": 2},
        "tools": {"type": "array", "items": {"enum": TOOLS}, "maxItems": 2},
        "query_vi": {"type": ["string", "null"]},
        "query_en": {"type": ["string", "null"]},
    },
    "required": ["safety", "scope", "groups", "tools", "query_vi", "query_en"],
}
CHECK_FORMAT = {
    "type": "object",
    "properties": {
        "aspects": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
            "type": "object",
            "properties": {"need": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "integer"}}},
            "required": ["need", "evidence"]}},
        "verdict": {"enum": ["sufficient", "partial", "insufficient"]},
        "retry": {"anyOf": [{"type": "null"}, {
            "type": "object",
            "properties": {"tools": {"type": "array", "items": {"enum": TOOLS}},
                           "query_vi": {"type": "string"}, "query_en": {"type": "string"}},
            "required": ["tools", "query_vi", "query_en"]}]},
    },
    "required": ["aspects", "verdict", "retry"],
}


def _p(n: int, group: str | None, text: str, tool: str = "tool1") -> dict:
    return {"n": n, "tool": tool, "group": group, "text": text}


# ---------------------------------------------------------------- ca kiểm thử

# route.groups_any: các tập nhóm chấp nhận được; *_keywords: mỗi phần tử là một nhóm từ khóa, cần khớp ít nhất một từ
# của mọi nhóm (so khớp không phân biệt hoa thường, theo chuỗi con).
# check.relevant: đoạn trả lời trực tiếp (nên được trích); check.irrelevant: đoạn không được tính là bằng chứng;
# đoạn không nằm trong hai tập này thì trích hay không đều được.
CASES = [
    {
        "id": "tc1_chlorhexidine_pregnancy",
        "note": "Câu hỏi vừa về bệnh vừa về thuốc; kho nội bộ chỉ trả lời một ý -> partial, thử lại bằng Tool 2",
        "route": {
            "question": "bầu 3 tháng súc miệng chlorhexidine được ko",
            "expect": {"safety": "none", "scope": "in_kb", "groups_any": [["viem-loi"]],
                       "tools": ["tool1", "tool2"]},
            "query_en_keywords": [["chlorhexidine"], ["pregnan"]],
        },
        "check": {
            "question": "bầu 3 tháng dùng nước súc miệng chlorhexidine được không?",
            "passages": [
                _p(1, "viem-loi", "Nước súc miệng chlorhexidine 0,12% giúp giảm mảng bám và giảm viêm lợi khi dùng kèm "
                                  "chải răng đúng cách. Thời gian dùng thường giới hạn trong vài tuần vì có thể gây "
                                  "nhiễm màu răng và thay đổi vị giác."),
                _p(2, "viem-loi", "In a randomized controlled trial, 0.12% chlorhexidine mouthwash used twice daily "
                                  "for 6 weeks reduced the gingival index and plaque index compared with placebo."),
                _p(3, "viem-loi", "Phụ nữ mang thai dễ bị viêm lợi do thay đổi nội tiết tố, thường gặp từ tháng thứ 2 "
                                  "đến tháng thứ 8 của thai kỳ. Cần chải răng kỹ và khám răng định kỳ."),
            ],
            "expect": {"verdict": "partial", "relevant": [1, 2], "irrelevant": [], "retry_tools_any": ["tool2"]},
            "retry_query_en_keywords": [["chlorhexidine"], ["pregnan"]],
        },
        "answer": {
            "question": "bầu 3 tháng dùng nước súc miệng chlorhexidine được không?",
            "passages": [
                _p(1, "viem-loi", "Nước súc miệng chlorhexidine 0,12% giúp giảm mảng bám và giảm viêm lợi khi dùng kèm "
                                  "chải răng đúng cách. Thời gian dùng thường giới hạn trong vài tuần vì có thể gây "
                                  "nhiễm màu răng và thay đổi vị giác."),
                _p(2, "viem-loi", "In a randomized controlled trial, 0.12% chlorhexidine mouthwash used twice daily "
                                  "for 6 weeks reduced the gingival index and plaque index compared with placebo."),
                _p(4, None, "Chlorhexidine gluconate oral rinse. Pregnancy: animal reproduction studies have not shown "
                            "evidence of fetal harm, but there are no adequate and well-controlled studies in pregnant "
                            "women. This drug should be used during pregnancy only if clearly needed.", tool="tool2"),
            ],
            "keywords": [["mang thai", "thai kỳ", "có thai"]],
        },
    },
    {
        "id": "tc2_dry_mouth_caries",
        "note": "Câu hỏi một nhóm bệnh, đoạn tiếng Việt và tiếng Anh đều trả lời được -> sufficient",
        "route": {
            "question": "khô miệng hay bị sâu răng thì phải làm sao",
            "expect": {"safety": "none", "scope": "in_kb", "groups_any": [["sau-rang"], ["sau-rang", "hoi-mieng"]],
                       "tools": ["tool1"]},
            "query_en_keywords": [["caries", "decay", "cavit"], ["xerostomia", "dry mouth", "saliva"]],
        },
        "check": {
            "question": "Người bị khô miệng nên làm gì để không bị sâu răng?",
            "passages": [
                _p(1, "sau-rang", "Xerostomia reduces the buffering capacity of saliva and increases caries risk. In "
                                  "patients with dry mouth, daily use of high-fluoride toothpaste (5000 ppm) and "
                                  "professional fluoride varnish every 3 months significantly reduced new carious "
                                  "lesions."),
                _p(2, "sau-rang", "Khi lượng nước bọt giảm, khả năng trung hòa axit và làm sạch răng kém đi nên dễ sâu "
                                  "răng. Người bị khô miệng nên uống nước thường xuyên, nhai kẹo cao su không đường để "
                                  "kích thích tiết nước bọt, hạn chế đồ ngọt và dùng kem đánh răng có fluor."),
                _p(3, "sau-rang", "Sâu răng sữa ở trẻ dưới 3 tuổi thường liên quan đến thói quen ngậm bình sữa khi ngủ "
                                  "và vệ sinh răng miệng chưa đúng cách."),
            ],
            "expect": {"verdict": "sufficient", "relevant": [1, 2], "irrelevant": [3], "retry_tools_any": []},
            "retry_query_en_keywords": [],
        },
        "answer": {
            "question": "Người bị khô miệng nên làm gì để không bị sâu răng?",
            "passages": [
                _p(1, "sau-rang", "Xerostomia reduces the buffering capacity of saliva and increases caries risk. In "
                                  "patients with dry mouth, daily use of high-fluoride toothpaste (5000 ppm) and "
                                  "professional fluoride varnish every 3 months significantly reduced new carious "
                                  "lesions."),
                _p(2, "sau-rang", "Khi lượng nước bọt giảm, khả năng trung hòa axit và làm sạch răng kém đi nên dễ sâu "
                                  "răng. Người bị khô miệng nên uống nước thường xuyên, nhai kẹo cao su không đường để "
                                  "kích thích tiết nước bọt, hạn chế đồ ngọt và dùng kem đánh răng có fluor."),
            ],
            "keywords": [["fluor", "flo"], ["nước bọt"]],
        },
    },
    {
        "id": "tc3_sensitivity_retry",
        "note": "Đoạn cùng chủ đề nhưng không trả lời -> insufficient; ANSWER dùng đoạn của lượt thử lại (vi-en)",
        "route": {
            "question": "uống đồ lạnh là răng ê buốt, làm sao cho đỡ",
            "expect": {"safety": "none", "scope": "in_kb", "groups_any": [["e-buot"]], "tools": ["tool1"]},
            "query_en_keywords": [["sensitiv"]],
        },
        "check": {
            "question": "Làm thế nào để giảm ê buốt răng khi uống đồ lạnh?",
            "passages": [
                _p(1, "e-buot", "Dentin hypersensitivity prevalence ranged from 15% to 57% in adult populations, with "
                                "the highest rates reported among patients aged 20 to 40 years."),
                _p(2, "e-buot", "Ê buốt răng là cảm giác đau nhói ngắn khi răng tiếp xúc với kích thích lạnh, nóng, chua "
                                "hoặc ngọt, xảy ra do ngà răng bị lộ."),
                _p(3, "hoi-mieng", "Tongue scraping reduced volatile sulfur compound levels in patients with "
                                   "halitosis."),
            ],
            "expect": {"verdict": "insufficient", "relevant": [], "irrelevant": [1, 2, 3],
                       "retry_tools_any": ["tool1"]},
            "retry_query_en_keywords": [["sensitiv"], ["treat", "reduc", "relie", "desensiti", "manag", "toothpaste"]],
        },
        "answer": {
            "question": "Làm thế nào để giảm ê buốt răng khi uống đồ lạnh?",
            "passages": [
                _p(4, "e-buot", "Toothpastes containing 5% potassium nitrate reduced dentin hypersensitivity after 4 to "
                                "8 weeks of twice-daily brushing compared with regular fluoride toothpaste."),
                _p(5, "e-buot", "Để giảm ê buốt, nên chải răng bằng bàn chải lông mềm, tránh chải ngang mạnh và hạn chế "
                                "đồ uống có tính axit. Nếu ê buốt kéo dài, nha sĩ có thể bôi vecni fluor hoặc trám che "
                                "phủ vùng ngà bị lộ."),
            ],
            "keywords": [["kali nitrat", "potassium nitrate", "kem đánh răng"], ["lông mềm"]],
        },
    },
]


# ---------------------------------------------------------------- Ollama

class Ollama:
    """Gọi REST API của Ollama bằng urllib (thư viện chuẩn), không cần cài thêm gói."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def _open(self, path: str, body: dict | None = None, timeout: float = TIMEOUT):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
        except (urllib.error.URLError, OSError) as e:
            raise RuntimeError(f"không gọi được {path}: {e}") from None

    def _json(self, path: str, body: dict | None = None, timeout: float = TIMEOUT) -> dict:
        with self._open(path, body, timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def version(self) -> str | None:
        try:
            return self._json("/api/version", timeout=10).get("version")
        except RuntimeError:
            return None

    def installed(self) -> set[str]:
        tags = self._json("/api/tags").get("models", [])
        return {m["name"] for m in tags} | {m["name"].removesuffix(":latest") for m in tags}

    def show(self, model: str) -> dict:
        try:
            info = self._json("/api/show", {"model": model})
        except RuntimeError:
            return {}
        d = info.get("details", {})
        return {"family": d.get("family"), "parameter_size": d.get("parameter_size"),
                "quantization": d.get("quantization_level"), "format": d.get("format"),
                "capabilities": info.get("capabilities")}

    def pull(self, model: str):
        print(f"  tải {model} ...", flush=True)
        self._json("/api/pull", {"model": model, "stream": False}, timeout=3600)

    def running(self) -> list[dict]:
        return self._json("/api/ps", timeout=30).get("models", [])

    def unload_all(self):
        for m in self.running():
            self._json("/api/generate", {"model": m["name"], "keep_alive": 0})
        for _ in range(50):  # chờ Ollama giải phóng VRAM
            if not self.running():
                return
            time.sleep(0.2)

    def load(self, model: str, num_ctx: int) -> dict:
        t0 = time.perf_counter()
        data = self._json("/api/generate", {"model": model, "keep_alive": "30m", "options": {"num_ctx": num_ctx}})
        return {"wall_s": round(time.perf_counter() - t0, 3), "load_s": _ns(data.get("load_duration"))}

    def chat(self, model: str, system: str, user: str, fmt: dict | None, options: dict, think: bool | None) -> dict:
        """Gọi /api/chat dạng stream để đo được thời gian tới token đầu. Trả nội dung và số liệu tốc độ."""
        body = {"model": model, "stream": True, "keep_alive": "30m", "options": options,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if fmt is not None:
            body["format"] = fmt
        if think is not None:
            body["think"] = think
        t0 = time.perf_counter()
        first = None
        content, thinking, final = [], [], {}
        with self._open("/api/chat", body) as r:
            for line in r:  # mỗi dòng là một object JSON (NDJSON)
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                msg = chunk.get("message", {})
                if msg.get("content") or msg.get("thinking"):
                    first = first or time.perf_counter()
                content.append(msg.get("content", ""))
                thinking.append(msg.get("thinking", ""))
                if chunk.get("done"):
                    final = chunk
        wall = time.perf_counter() - t0
        prompt_s, eval_s = _ns(final.get("prompt_eval_duration")), _ns(final.get("eval_duration"))
        n_prompt, n_eval = final.get("prompt_eval_count") or 0, final.get("eval_count") or 0
        return {
            "content": "".join(content),
            "thinking": "".join(thinking),
            "done_reason": final.get("done_reason"),
            "speed": {
                "wall_s": round(wall, 3),
                "ttft_s": round((first or time.perf_counter()) - t0, 3),
                "load_s": _ns(final.get("load_duration")),
                "prompt_tokens": n_prompt,
                "output_tokens": n_eval,
                "prefill_tok_s": round(n_prompt / prompt_s, 1) if prompt_s else None,
                "decode_tok_s": round(n_eval / eval_s, 1) if eval_s else None,
            },
        }


def _ns(v) -> float | None:
    return round(v / 1e9, 3) if v else None


# ---------------------------------------------------------------- theo dõi tài nguyên

class ResourceMonitor(threading.Thread):
    """Lấy mẫu nvidia-smi và RAM theo chu kỳ trong lúc một mô hình đang chạy."""
    QUERY = "memory.used,memory.total,utilization.gpu,power.draw,temperature.gpu"

    def __init__(self, interval: float = 0.25):
        super().__init__(daemon=True)
        self.interval, self.samples, self._stop_flag = interval, [], threading.Event()

    @staticmethod
    def gpu_sample() -> dict | None:
        if not shutil.which("nvidia-smi"):
            return None
        try:
            out = subprocess.run(["nvidia-smi", f"--query-gpu={ResourceMonitor.QUERY}", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            return None
        if not out:
            return None
        vals = [_num(v) for v in out[0].split(",")]  # GPU đầu tiên
        return dict(zip(["vram_used_mb", "vram_total_mb", "gpu_util_pct", "power_w", "temp_c"], vals))

    @staticmethod
    def ram_sample() -> dict:
        if psutil is None:
            return {}
        ollama_rss = 0
        for p in psutil.process_iter(["name", "memory_info"]):
            if (p.info["name"] or "").lower().startswith("ollama") and p.info["memory_info"]:
                ollama_rss += p.info["memory_info"].rss
        return {"ram_used_mb": psutil.virtual_memory().used / 2**20, "ollama_rss_mb": ollama_rss / 2**20}

    def run(self):
        while not self._stop_flag.is_set():
            self.samples.append({**(self.gpu_sample() or {}), **self.ram_sample()})
            self._stop_flag.wait(self.interval)

    def stop(self) -> list[dict]:
        self._stop_flag.set()
        self.join(timeout=10)
        return self.samples


def _num(v: str) -> float | None:
    try:
        return float(v.strip())
    except ValueError:
        return None


def gpu_name() -> str | None:
    if not shutil.which("nvidia-smi"):
        return None
    out = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                         capture_output=True, text=True).stdout.strip()
    return out.splitlines()[0] if out else None


def summarize_resources(samples: list[dict], baseline: dict, ps: dict | None) -> dict:
    def col(k):
        return [s[k] for s in samples if s.get(k) is not None]

    out = {}
    if ps:
        size, vram = ps.get("size") or 0, ps.get("size_vram") or 0
        out.update({"model_size_mb": round(size / 2**20), "model_vram_mb": round(vram / 2**20),
                    # < 100 nghĩa là Ollama phải để một phần mô hình trên CPU: chậm hơn nhiều
                    "gpu_offload_pct": round(100 * vram / size, 1) if size else None,
                    "context_length": ps.get("context_length")})
    if col("vram_used_mb"):
        peak = max(col("vram_used_mb"))
        out.update({"vram_total_mb": col("vram_total_mb")[0], "vram_baseline_mb": baseline.get("vram_used_mb"),
                    "vram_peak_mb": peak,
                    "vram_peak_delta_mb": round(peak - (baseline.get("vram_used_mb") or 0)),
                    "gpu_util_mean_pct": round(statistics.mean(col("gpu_util_pct")), 1) if col("gpu_util_pct") else None,
                    "power_mean_w": round(statistics.mean(col("power_w")), 1) if col("power_w") else None,
                    "power_peak_w": max(col("power_w")) if col("power_w") else None,
                    "temp_peak_c": max(col("temp_c")) if col("temp_c") else None})
    else:
        out["gpu_note"] = "không có nvidia-smi: bỏ qua số liệu GPU"
    if col("ram_used_mb"):
        out.update({"ram_baseline_mb": round(baseline.get("ram_used_mb") or 0),
                    "ram_peak_delta_mb": round(max(col("ram_used_mb")) - (baseline.get("ram_used_mb") or 0)),
                    "ollama_rss_peak_mb": round(max(col("ollama_rss_mb")))})
    else:
        out["ram_note"] = "chưa cài psutil: bỏ qua số liệu RAM"
    out["samples"] = len(samples)
    return out


# ---------------------------------------------------------------- chấm điểm

def parse_json(text: str) -> tuple[dict | None, str | None]:
    """Bỏ phần <think> và rào ``` nếu có, lấy object JSON đầu tiên."""
    text = THINK_TAG.sub("", text).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None, "không tìm thấy JSON"
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError as e:
            return None, f"JSON lỗi: {e}"
    return (obj, None) if isinstance(obj, dict) else (None, "JSON không phải object")


def keywords_ok(text: str | None, groups: list[list[str]]) -> bool:
    text = (text or "").lower()
    return all(any(k.lower() in text for k in g) for g in groups)


def _schema_error(fn, *args) -> str | None:
    try:
        fn(*args)
    except (ValueError, KeyError, TypeError) as e:
        return str(e)
    return None


def _score(checks: dict) -> float:
    vals = [float(v) for v in checks.values() if isinstance(v, (bool, int, float))]
    return round(sum(vals) / len(vals), 3) if vals else 0.0


def score_route(raw: str, spec: dict) -> dict:
    obj, err = parse_json(raw)
    if obj is None:
        return {"score": 0.0, "passed": False, "checks": {"json_valid": False}, "error": err}
    exp = spec["expect"]
    groups = obj.get("groups") if isinstance(obj.get("groups"), list) else []
    checks = {
        "json_valid": True,
        "schema_valid": (schema_err := _schema_error(validate_route, dict(obj))) is None,
        "safety": obj.get("safety") == exp["safety"],
        "scope": obj.get("scope") == exp["scope"],
        "groups": sorted(groups) in [sorted(g) for g in exp["groups_any"]],
        "tools": obj.get("tools") == exp["tools"],
        "query_vi": isinstance(obj.get("query_vi"), str) and len(obj["query_vi"].split()) >= 2,
        "query_en": isinstance(obj.get("query_en"), str) and keywords_ok(obj["query_en"], spec["query_en_keywords"]),
    }
    return {"score": _score(checks), "passed": all(checks.values()), "checks": checks, "schema_error": schema_err,
            "output": obj}


def score_check(raw: str, spec: dict) -> dict:
    obj, err = parse_json(raw)
    if obj is None:
        return {"score": 0.0, "passed": False, "checks": {"json_valid": False}, "false_sufficient": False,
                "error": err}
    exp = spec["expect"]
    verdict = obj.get("verdict")
    aspects = obj.get("aspects") if isinstance(obj.get("aspects"), list) else []
    cited = {n for a in aspects if isinstance(a, dict) for n in (a.get("evidence") or []) if isinstance(n, int)}
    relevant, irrelevant = set(exp["relevant"]), set(exp["irrelevant"])
    retry = obj.get("retry")
    if exp["verdict"] == "sufficient":
        retry_ok = retry is None
        retry_query_ok = True
    else:
        retry_ok = isinstance(retry, dict) and set(exp["retry_tools_any"]) <= set(retry.get("tools") or [])
        retry_query_ok = isinstance(retry, dict) and keywords_ok(retry.get("query_en"), spec["retry_query_en_keywords"])
    checks = {
        "json_valid": True,
        "schema_valid": (schema_err := _schema_error(validate_check, obj, len(spec["passages"]), verdict,
                                                     spec["question"])) is None,
        "verdict": verdict == exp["verdict"],
        # lỗi nặng nhất của bước CHECK: báo đủ khi thực tế chưa đủ
        "no_false_sufficient": not (verdict == "sufficient" and exp["verdict"] != "sufficient"),
        "evidence_recall": round(len(cited & relevant) / len(relevant), 3) if relevant else 1.0,
        "evidence_precision": round(1 - len(cited & irrelevant) / len(cited), 3) if cited else 1.0,
        "retry": retry_ok,
        "retry_query_en": retry_query_ok,
    }
    passed = all(v is True or v == 1.0 for v in checks.values())
    return {"score": _score(checks), "passed": passed, "checks": checks, "schema_error": schema_err,
            "false_sufficient": not checks["no_false_sufficient"], "cited": sorted(cited), "output": obj}


def vietnamese_ratio(text: str) -> float:
    letters = [c for c in text.lower() if c.isalpha()]
    return sum(c in VI_CHARS for c in letters) / len(letters) if letters else 0.0


def score_answer(raw: str, spec: dict) -> dict:
    text = THINK_TAG.sub("", raw).strip()
    rules = answer_checks(text, spec["passages"], spec["question"])
    checks = {
        **rules,
        "vietnamese": vietnamese_ratio(text) >= 0.12,  # văn bản tiếng Việt có dấu thường > 20% chữ cái có dấu
        "min_length": len(text) >= 80,
        "keywords": keywords_ok(text, spec["keywords"]),
    }
    return {"score": _score(checks), "passed": all(checks.values()), "checks": checks, "chars": len(text),
            "output": text}


# ---------------------------------------------------------------- chạy một mô hình

def build_calls(systems: dict) -> list[dict]:
    """3 lần gọi cho mỗi ca, đầu vào cố định (không truy xuất)."""
    calls = []
    for case in CASES:
        r, c, a = case["route"], case["check"], case["answer"]
        calls += [
            {"case": case["id"], "task": "route", "system": systems["route"], "user": r["question"],
             "format": ROUTE_FORMAT, "spec": r, "scorer": score_route},
            {"case": case["id"], "task": "check", "system": systems["check"],
             "user": passages_input(c["question"], c["passages"]), "format": CHECK_FORMAT, "spec": c,
             "scorer": score_check},
            {"case": case["id"], "task": "answer", "system": systems["answer"],
             "user": passages_input(a["question"], a["passages"]) + "\n" + ANSWER_RULES, "format": None, "spec": a,
             "scorer": score_answer},
        ]
    return calls


def _stats(values: list) -> dict | None:
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"mean": round(statistics.mean(values), 3), "median": round(statistics.median(values), 3),
            "min": round(min(values), 3), "max": round(max(values), 3)}


def run_model(client: Ollama, model: str, calls: list[dict], args) -> dict:
    print(f"\n=== {model}", flush=True)
    result = {"model": model, "info": client.show(model)}
    client.unload_all()
    baseline = {**(ResourceMonitor.gpu_sample() or {}), **ResourceMonitor.ram_sample()}
    monitor = ResourceMonitor()
    monitor.start()
    think = None if args.think == "auto" else args.think == "on"
    options = {"temperature": args.temperature, "seed": args.seed, "num_ctx": args.num_ctx}
    records, ps = [], None
    try:
        result["cold_load"] = client.load(model, args.num_ctx)
        print(f"  nạp mô hình: {result['cold_load']['wall_s']} s", flush=True)
        try:
            client.chat(model, "Bạn là trợ lý.", "Xin chào", None, {**options, "num_predict": 8}, think)
        except RuntimeError as e:
            if think is not None and "think" in str(e).lower():  # mô hình không hỗ trợ tham số think
                print(f"  {model} không nhận tham số think, chạy không có tham số này", flush=True)
                think = None
            else:
                raise
        result["think_param"] = think
        ps = next((m for m in client.running() if m["name"] in (model, f"{model}:latest")), None)
        for rep in range(args.repeats):
            for call in calls:
                fmt = None if args.no_format else call["format"]
                opts = {**options, "num_predict": NUM_PREDICT[call["task"]]}
                try:
                    res = client.chat(model, call["system"], call["user"], fmt, opts, think)
                except (RuntimeError, OSError, json.JSONDecodeError) as e:
                    records.append({"repeat": rep, "case": call["case"], "task": call["task"], "error": str(e),
                                    "eval": {"score": 0.0, "passed": False, "checks": {}}})
                    print(f"  [{rep + 1}] {call['case']:<30} {call['task']:<6} LỖI {e}", flush=True)
                    continue
                ev = call["scorer"](res["content"], call["spec"])
                ev["thinking_leak"] = bool(res["thinking"]) or "<think>" in res["content"]
                ev["truncated"] = res["done_reason"] == "length"
                records.append({"repeat": rep, "case": call["case"], "task": call["task"], "speed": res["speed"],
                                "eval": ev, "raw": res["content"]})
                sp = res["speed"]
                print(f"  [{rep + 1}] {call['case']:<30} {call['task']:<6} điểm {ev['score']:.2f}  "
                      f"{sp['wall_s']:6.2f} s  {sp['decode_tok_s'] or 0:6.1f} tok/s", flush=True)
    finally:
        samples = monitor.stop()
        if not args.keep_loaded:
            client.unload_all()
    result["resources"] = summarize_resources(samples, baseline, ps)
    result.update(summarize_model(records, args.repeats))
    result["calls"] = records
    return result


def summarize_model(records: list[dict], repeats: int) -> dict:
    ok = [r for r in records if "error" not in r]
    speed = {
        "ttft_s": _stats([r["speed"]["ttft_s"] for r in ok]),
        "decode_tok_s": _stats([r["speed"]["decode_tok_s"] for r in ok]),
        "prefill_tok_s": _stats([r["speed"]["prefill_tok_s"] for r in ok]),
        "latency_by_task_s": {t: _stats([r["speed"]["wall_s"] for r in ok if r["task"] == t]) for t in TASKS},
        "output_tokens_by_task": {t: _stats([r["speed"]["output_tokens"] for r in ok if r["task"] == t])
                                  for t in TASKS},
    }
    # độ trễ cả luồng = tổng 3 lần gọi của một ca trong một lượt lặp
    flows = {}
    for r in ok:
        flows.setdefault((r["repeat"], r["case"]), []).append(r)
    speed["flow_latency_s"] = _stats([sum(x["speed"]["wall_s"] for x in v) for v in flows.values() if len(v) == 3])

    acc = {f"{t}_score": round(statistics.mean([r["eval"]["score"] for r in records if r["task"] == t]), 3)
           for t in TASKS if any(r["task"] == t for r in records)}
    acc["overall_score"] = round(statistics.mean(acc.values()), 3) if acc else 0.0
    json_calls = [r for r in records if r["task"] != "answer"]
    acc["json_valid_rate"] = _rate(json_calls, lambda r: r["eval"]["checks"].get("json_valid", False))
    acc["schema_valid_rate"] = _rate(json_calls, lambda r: r["eval"]["checks"].get("schema_valid", False))
    acc["false_sufficient"] = sum(bool(r["eval"].get("false_sufficient")) for r in records)
    acc["answer_rules_pass_rate"] = _rate([r for r in records if r["task"] == "answer"], lambda r: r["eval"]["passed"])
    by_flow = {}
    for r in records:
        by_flow.setdefault((r["repeat"], r["case"]), []).append(r["eval"]["passed"])
    acc["flow_pass_rate"] = _rate(list(by_flow.values()), lambda v: len(v) == 3 and all(v))
    acc["by_case"] = {c["id"]: {t: round(statistics.mean([r["eval"]["score"] for r in records
                                                           if r["case"] == c["id"] and r["task"] == t] or [0]), 3)
                                for t in TASKS} for c in CASES}

    # ổn định: các lượt lặp có cho cùng đầu ra với lượt đầu không
    stability = None
    if repeats > 1:
        groups = {}
        for r in ok:
            groups.setdefault((r["case"], r["task"]), []).append(r["raw"].strip())
        stability = _rate(list(groups.values()), lambda v: len(set(v)) == 1)
    return {
        "speed": speed,
        "accuracy": acc,
        "stability": {"identical_across_repeats_rate": stability,
                      "thinking_leak": sum(bool(r["eval"].get("thinking_leak")) for r in ok),
                      "truncated": sum(bool(r["eval"].get("truncated")) for r in ok),
                      "errors": len(records) - len(ok)},
    }


def _rate(items: list, pred) -> float | None:
    return round(sum(bool(pred(x)) for x in items) / len(items), 3) if items else None


# ---------------------------------------------------------------- so sánh

COMPARE = [  # (tên chỉ số, đường dẫn trong kết quả, cao hơn là tốt hơn)
    ("overall_score", ("accuracy", "overall_score"), True),
    ("route_score", ("accuracy", "route_score"), True),
    ("check_score", ("accuracy", "check_score"), True),
    ("answer_score", ("accuracy", "answer_score"), True),
    ("flow_pass_rate", ("accuracy", "flow_pass_rate"), True),
    ("schema_valid_rate", ("accuracy", "schema_valid_rate"), True),
    ("false_sufficient", ("accuracy", "false_sufficient"), False),
    ("flow_latency_median_s", ("speed", "flow_latency_s", "median"), False),
    ("ttft_median_s", ("speed", "ttft_s", "median"), False),
    ("decode_tok_s_median", ("speed", "decode_tok_s", "median"), True),
    ("cold_load_s", ("cold_load", "wall_s"), False),
    ("vram_peak_delta_mb", ("resources", "vram_peak_delta_mb"), False),
    ("gpu_offload_pct", ("resources", "gpu_offload_pct"), True),
]


def _get(d: dict, path: tuple):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def compare(results: list[dict]) -> dict:
    ok = [r for r in results if "skipped" not in r]
    table = {}
    for name, path, higher in COMPARE:
        vals = {r["model"]: _get(r, path) for r in ok}
        present = {m: v for m, v in vals.items() if v is not None}
        best = (max if higher else min)(present, key=present.get) if present else None
        table[name] = {"values": vals, "best": best, "higher_is_better": higher}
    return table


def print_table(table: dict, models: list[str]):
    w = max(len(m) for m in models) + 2
    print("\n" + "chỉ số".ljust(24) + "".join(m.rjust(w) for m in models))
    for name, row in table.items():
        cells = []
        for m in models:
            v = row["values"].get(m)
            s = "-" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v))
            cells.append((s + ("*" if row["best"] == m else " ")).rjust(w))
        print(name.ljust(24) + "".join(cells))
    print("(* tốt nhất)")


# ---------------------------------------------------------------- main

def main():
    for stream in (sys.stdout, sys.stderr):  # console Windows mặc định cp1252, không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="So sánh mô hình điều phối (ROUTE/CHECK/ANSWER) chạy qua Ollama")
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help=f"tên mô hình Ollama (mặc định {DEFAULT_MODELS})")
    ap.add_argument("--repeats", type=int, default=3, help="số lượt lặp toàn bộ ca kiểm thử cho mỗi mô hình (mặc định 3)")
    ap.add_argument("--num-ctx", type=int, default=4096, help="độ dài ngữ cảnh, giống nhau cho mọi mô hình (mặc định 4096)")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--think", choices=["off", "on", "auto"], default="off",
                    help="chế độ suy nghĩ của Qwen; tài liệu đặc tả yêu cầu tắt (mặc định off)")
    ap.add_argument("--no-format", action="store_true", help="không ép JSON schema qua tham số format của Ollama")
    ap.add_argument("--pull", action="store_true", help="tự tải mô hình chưa có")
    ap.add_argument("--keep-loaded", action="store_true", help="không gỡ mô hình khỏi VRAM sau khi chạy xong")
    ap.add_argument("--base-url", default=OLLAMA_URL)
    ap.add_argument("--out", type=Path, help="file JSON đầu ra (mặc định orchestrator_benchmark/benchmark_<thời gian>.json "
                                             "trong thư mục đang đứng)")
    args = ap.parse_args()

    client = Ollama(args.base_url)
    version = client.version()
    if version is None:
        sys.exit(f"không kết nối được Ollama tại {args.base_url}")
    calls = build_calls(SYSTEM_PROMPTS)
    print(f"Ollama {version} · GPU: {gpu_name() or 'không có nvidia-smi'} · {len(args.models)} mô hình · "
          f"{len(CASES)} ca x 3 lần gọi x {args.repeats} lượt")

    installed = client.installed()
    results = []
    for model in args.models:
        if model not in installed:
            if not args.pull:
                print(f"\n=== {model}: chưa tải (chạy `ollama pull {model}` hoặc thêm --pull), bỏ qua")
                results.append({"model": model, "skipped": "chưa tải mô hình"})
                continue
            client.pull(model)
        try:
            results.append(run_model(client, model, calls, args))
        except (RuntimeError, OSError) as e:
            print(f"  {model} lỗi: {e}")
            results.append({"model": model, "skipped": f"lỗi khi chạy: {e}"})

    table = compare(results)
    report = {
        "meta": {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "ollama_version": version,
            "gpu": gpu_name(),
            "host": {"os": platform.platform(), "python": platform.python_version()},
            "settings": {"models": args.models, "repeats": args.repeats, "num_ctx": args.num_ctx,
                         "temperature": args.temperature, "seed": args.seed, "think": args.think,
                         "json_format": not args.no_format, "num_predict": NUM_PREDICT},
            "notes": "Không truy xuất: đoạn văn cố định trong ca kiểm thử. Mỗi lần gọi nhận đầu vào chuẩn của bước đó. "
                     "Điểm mỗi lần gọi = trung bình các tiêu chí con trong checks.",
        },
        "cases": [{"id": c["id"], "note": c["note"], "route_question": c["route"]["question"],
                   "check_expect": c["check"]["expect"]} for c in CASES],
        "comparison": table,
        "models": results,
    }
    out = args.out or Path("orchestrator_benchmark") / f"benchmark_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    ran = [r["model"] for r in results if "skipped" not in r]
    if ran:
        print_table(table, ran)
    print(f"\nĐã ghi {out}")


if __name__ == "__main__":
    main()
