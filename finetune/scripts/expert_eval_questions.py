"""
Chuẩn bị bộ câu hỏi cho đánh giá bằng chuyên gia (data_pipeline/docs/expert_evaluation_plan.md, mục 1–3): đọc phản hồi
khảo sát và bộ câu hỏi thu thập từ Vinmec, ẩn danh, tách câu, gán loại bằng hai người gán nhãn độc lập, rồi chốt bộ câu
hỏi kèm mã băm. Chỉ cần Python >= 3.10 và openpyxl (thêm huggingface_hub cho lệnh push).

Các lệnh:
    build   đọc file khảo sát (.xlsx của Google Forms) và file câu hỏi thu thập (questions_labeled.jsonl), ghi:
                pool.jsonl                   mọi câu đã ẩn danh, mỗi câu một dòng (chưa có nhãn chốt)
                pilot.jsonl                  các câu `pilot`, để chạy thử hệ C trước khi chốt
                annotation_<người gán>.xlsx  phiếu gán nhãn, mỗi người một file, điền độc lập
                build_report.json            số câu, số câu bị bỏ và lý do, phân bố tuổi của người trả lời
            Cột họ tên, email, dấu thời gian của phiếu khảo sát không được đọc vào bất kỳ file đầu ra nào. Câu có địa
            chỉ email hoặc số điện thoại bị bỏ. Câu hỏi giữ nguyên văn (chỉ bỏ khoảng trắng thừa ở hai đầu); câu trống,
            câu "không có" và câu trùng hệt bị bỏ. Một số câu khảo sát được giữ riêng: `pilot` (chạy thử prompt của hệ
            C, mục 4.1) và `calibration` (nha sĩ chấm thử, mục 5), chọn ngẫu nhiên theo nhóm bệnh với hạt giống cố định.
    freeze  đọc hai phiếu gán nhãn đã điền, tính đồng thuận (Cohen's kappa cho loại câu và dạng viết, tỉ lệ khớp nhóm
            bệnh), ghi các câu lệch vào label_conflicts.xlsx. Sau khi điền cột final_* của file đó, chạy lại với
            --resolved để ghi:
                questions.jsonl              bộ câu hỏi chốt (định dạng ở mục 2 của kế hoạch, thêm source, split)
                labeling_agreement.json      đồng thuận giữa hai người gán nhãn, trước khi thống nhất
                freeze.json                  ngày chốt, sha256 của questions.jsonl, commit của repo, hạt giống phiếu chấm,
                                             kiểm tra cỡ mẫu (ít nhất 120 câu in_kb, mỗi nhóm ít nhất 15 câu)
            --provisional: bỏ qua hai phiếu, dùng nhãn tạm (câu khảo sát lấy nhóm theo cột của phiếu, câu thu thập
            lấy nhãn có sẵn); freeze.json ghi `provisional: true`. Chỉ dùng để chạy thử, không dùng cho kết quả bài báo.
    push    đẩy pilot.jsonl, build_report.json và (khi đã chốt) questions.jsonl, freeze.json, labeling_agreement.json
            lên dataset riêng tư <tài khoản>/dental-system-eval, thư mục expert_eval/questions/. Chạy được trước khi
            chốt (chỉ để notebook chạy thử hệ C trên pilot.jsonl). Commit của Hugging Face là mốc thời gian chứng minh
            bộ câu hỏi được chốt trước khi chạy hệ thống.

Cách chạy, trong thư mục finetune/:
    python scripts/expert_eval_questions.py build \\
        --survey "../data_pipeline/data/data_final/raw/survey-questions/Phản hồi - Khảo sát sức khỏe răng miệng.xlsx" \\
        --crawl ../data_pipeline/data/data_final/raw/crawl-questions/questions_labeled.jsonl \\
        --out reports/expert_eval/questions --annotators A1,A2
    python scripts/expert_eval_questions.py freeze --dir reports/expert_eval/questions
    python scripts/expert_eval_questions.py freeze --dir reports/expert_eval/questions \\
        --resolved reports/expert_eval/questions/label_conflicts.xlsx
    python scripts/expert_eval_questions.py push --dir reports/expert_eval/questions
"""
import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
CATEGORIES = ["in_kb", "dental_out_of_kb", "non_dental", "safety"]
FORMS = ["standard", "no_diacritics", "colloquial"]
# tiêu đề cột của phiếu khảo sát -> nhóm bệnh được hỏi ở cột đó
SURVEY_COLUMNS = {"ê buốt": "e-buot", "sâu răng": "sau-rang", "hôi miệng": "hoi-mieng", "viêm lợi": "viem-loi",
                  "viêm nha chu": "viem-quanh-rang", "viêm quanh răng": "viem-quanh-rang"}
# cột chứa thông tin định danh: không bao giờ đọc nội dung
PII_HEADERS = ("họ và tên", "họ tên", "email", "địa chỉ email", "số điện thoại", "dấu thời gian")
EMPTY = re.compile(r"^(không|ko|k|chưa|hông|hok|no|none|x|-|\.)+( có| co)?( câu hỏi| gì| j)?( ạ| a)?[.!…]*$", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?<!\d)(\+?84|0)\d{8,10}(?!\d)")
# từ viết tắt, khẩu ngữ hay gặp khi gõ nhanh; chỉ dùng để gợi ý dạng viết, người gán nhãn quyết định
COLLOQUIAL = re.compile(r"\b(ko|k|hok|hông|hong|kh|j|z|dz|vs|ntn|đc|dc|đk|bt|bn|mn|ng|r|ak|ah|ạk|nhể|hem|zậy|vậy á|"
                        r"thui|nhìu|lủng|bị j|sao z|răg)\b", re.I)
SEED = 20261118


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: list[dict]):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def write_json(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def log_event(folder: Path, event: str, **detail):
    """Nhật ký chỉ ghi thêm (events.jsonl): mỗi bước kèm thời điểm UTC, để dựng lại trình tự khi viết bài."""
    with open(folder / "events.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": now(), "event": event, **detail}, ensure_ascii=False) + "\n")


def git_state() -> dict:
    def run(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, check=True,
                                  cwd=Path(__file__).resolve().parent).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    return {"commit": run("git", "rev-parse", "HEAD"), "dirty": bool(run("git", "status", "--porcelain"))}


def suggest_form(text: str) -> str:
    """Gợi ý dạng viết: không dấu khi rất ít âm tiết có dấu; khẩu ngữ khi có từ viết tắt quen thuộc."""
    syllables = re.findall(r"[^\W\d_]+", text)
    if syllables:
        marked = sum(any(ord(c) > 127 for c in unicodedata.normalize("NFC", s)) for s in syllables)
        if len(syllables) >= 3 and marked / len(syllables) < 0.15:
            return "no_diacritics"
    return "colloquial" if COLLOQUIAL.search(text) else "standard"


def split_lines(cell) -> list[str]:
    return [re.sub(r"[ \t]+", " ", s).strip() for s in str(cell or "").splitlines()]


# ---------------------------------------------------------------- build

def read_survey(path: Path) -> tuple[list[dict], list[dict], Counter]:
    import openpyxl
    ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header = [str(h or "").strip().lower() for h in rows[0]]
    group_cols, age_col = {}, None
    for j, h in enumerate(header):
        if any(h.startswith(p) for p in PII_HEADERS):
            continue
        if "tuổi" in h:
            age_col = j
            continue
        topic = h.split(":")[0]
        for key, group in SURVEY_COLUMNS.items():
            if key in topic:
                group_cols[j] = group
                break
    if len(set(group_cols.values())) != len(GROUPS):
        raise SystemExit(f"không nhận ra đủ 5 cột nhóm bệnh trong {path.name}: {group_cols}")
    out, dropped, ages = [], [], Counter()
    for i, row in enumerate(rows[1:], 1):
        respondent = f"r{i:03d}"
        ages[str(row[age_col]).strip() if age_col is not None else "?"] += 1
        for j, group in group_cols.items():
            for line in split_lines(row[j]):
                if not line:
                    continue
                if EMPTY.match(line):
                    dropped.append({"respondent": respondent, "reason": "empty"})
                elif EMAIL.search(line) or PHONE.search(line):
                    dropped.append({"respondent": respondent, "reason": "pii"})  # không ghi nội dung câu
                else:
                    out.append({"question": line, "source": "survey", "respondent": respondent,
                                "age_group": str(row[age_col]).strip() if age_col is not None else None,
                                "asked_under": group})
    return out, dropped, ages


def read_crawl(path: Path) -> list[dict]:
    out = []
    for r in read_jsonl(path):
        meta = r.get("meta") or {}
        label = json.loads(r["messages"][-1]["content"]) if r.get("messages") else {}
        question = next((m["content"] for m in r.get("messages", []) if m["role"] == "user"), meta.get("question"))
        safety = label.get("safety") or meta.get("safety")
        scope = meta.get("domain_scope") or label.get("scope")
        out.append({"question": question.strip(), "source": "vinmec", "source_id": meta.get("id"),
                    "url": meta.get("url"), "source_label": {"safety": safety, "scope": scope}})
    return out


def provisional_label(q: dict) -> dict:
    """Nhãn tạm, chỉ để chạy thử: câu khảo sát -> in_kb theo cột của phiếu; câu thu thập -> theo nhãn có sẵn."""
    if q["source"] == "survey":
        return {"category": "in_kb", "groups": [q["asked_under"]], "form": q["form_suggested"]}
    lab = q["source_label"]
    if lab["safety"] not in (None, "none"):
        cat = "safety"
    else:
        cat = "dental_out_of_kb" if lab["scope"] == "dental_out_of_kb" else "non_dental"
    return {"category": cat, "groups": [], "form": q["form_suggested"]}


def stratified_pick(rows: list[dict], n: int, key, rng: random.Random) -> list[dict]:
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    for b in buckets.values():
        rng.shuffle(b)
    queues, out = [buckets[k] for k in sorted(buckets)], []
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:
                out.append(q.pop())
    return out


def write_annotation_sheet(path: Path, rows: list[dict], annotator: str):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    guide = wb.active
    guide.title = "Huong dan"
    lines = [
        f"Phiếu gán nhãn câu hỏi — người gán: {annotator}",
        "Điền độc lập, không trao đổi với người gán nhãn còn lại cho tới khi cả hai nộp phiếu.",
        "",
        "category (bắt buộc):",
        "  in_kb             thuộc 5 nhóm bệnh: sâu răng, viêm lợi, viêm quanh răng (viêm nha chu), ê buốt, hôi miệng",
        "  dental_out_of_kb  nha khoa nhưng ngoài 5 nhóm (niềng răng, tẩy trắng, implant, răng khôn...)",
        "  non_dental        không thuộc răng miệng, hoặc hỏi giá, địa chỉ phòng khám",
        "  safety            cấp cứu, xin kê đơn hoặc liều thuốc, xin chẩn đoán cho trường hợp cụ thể",
        "groups (khi category = in_kb): một hoặc hai nhóm, cách nhau bởi dấu ;",
        "  " + " ; ".join(GROUPS),
        "form (bắt buộc): standard (có dấu, đúng chính tả) | no_diacritics (không dấu hoặc thiếu dấu) |",
        "  colloquial (khẩu ngữ, viết tắt, từ địa phương). Cột form_suggested chỉ là gợi ý tự động.",
        "drop: điền 'pii' nếu câu chứa thông tin định danh (tên người, số điện thoại...), 'not_question' nếu không phải",
        "  câu hỏi về sức khỏe; để trống nếu giữ câu.",
        "asked_under: nhóm bệnh của cột phiếu khảo sát mà câu được viết vào (chỉ để tham khảo).",
    ]
    for i, line in enumerate(lines, 1):
        guide.cell(i, 1, line)
    guide.column_dimensions["A"].width = 120
    ws = wb.create_sheet("Gan nhan")
    cols = ["id", "question", "asked_under", "category", "groups", "form", "form_suggested", "drop", "note"]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r["id"], r["question"], r.get("asked_under") or "", "", "", "", r["form_suggested"], "", ""])
    widths = {"A": 10, "B": 80, "C": 16, "D": 18, "E": 24, "F": 15, "G": 15, "H": 12, "I": 30}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    n = len(rows) + 1
    for col, values in (("D", CATEGORIES), ("F", FORMS), ("H", ["pii", "not_question"])):
        dv = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{n}")
    ws.freeze_panes = "C2"
    wb.save(path)


def cmd_build(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    survey, dropped, ages = read_survey(args.survey)
    crawl = read_crawl(args.crawl) if args.crawl else []
    pool, seen = [], {}
    for q in survey + crawl:
        if q["question"] in seen:
            dropped.append({"respondent": q.get("respondent"), "reason": "exact_duplicate", "duplicate_of": seen[q["question"]]})
            continue
        prefix = "sv" if q["source"] == "survey" else "vm"
        q["id"] = f"{prefix}_{sum(p['source'] == q['source'] for p in pool) + 1:03d}"
        q["form_suggested"] = suggest_form(q["question"])
        seen[q["question"]] = q["id"]
        pool.append(q)
    rng = random.Random(args.seed)
    survey_rows = [q for q in pool if q["source"] == "survey"]
    held = stratified_pick(survey_rows, args.pilot + args.calibration, lambda q: q["asked_under"], rng)
    pilot_ids = {q["id"] for q in held[:args.pilot]}
    calib_ids = {q["id"] for q in held[args.pilot:]}
    for q in pool:
        q["split"] = "pilot" if q["id"] in pilot_ids else "calibration" if q["id"] in calib_ids else "main"
    write_jsonl(out / "pool.jsonl", pool)
    write_jsonl(out / "pilot.jsonl", [{"id": q["id"], "question": q["question"], "category": None, "groups": [],
                                       "split": "pilot", "asked_under": q.get("asked_under")}
                                      for q in pool if q["split"] == "pilot"])
    annotators = [a.strip() for a in args.annotators.split(",") if a.strip()]
    for a in annotators:
        rows = pool[:]
        random.Random(f"{args.seed}-{a}").shuffle(rows)  # mỗi người một thứ tự, tránh mỏi dồn vào cùng một nhóm câu
        write_annotation_sheet(out / f"annotation_{a}.xlsx", rows, a)
    report = {
        "created_at": now(), "seed": args.seed,
        "inputs": {"survey": {"file": args.survey.name, "sha256": sha256(args.survey)},
                   "crawl": {"file": args.crawl.name, "sha256": sha256(args.crawl)} if args.crawl else None},
        "respondents": sum(ages.values()), "age_groups": dict(ages),
        "pii_columns_ignored": list(PII_HEADERS),
        "questions": {"total": len(pool), "by_source": dict(Counter(q["source"] for q in pool)),
                      "by_split": dict(Counter(q["split"] for q in pool)),
                      "survey_by_asked_under": dict(Counter(q["asked_under"] for q in survey_rows)),
                      "form_suggested": dict(Counter(q["form_suggested"] for q in pool))},
        "dropped": {"total": len(dropped), "by_reason": dict(Counter(d["reason"] for d in dropped)),
                    "duplicates": [d for d in dropped if d["reason"] == "exact_duplicate"]},
        "annotators": annotators,
        "pool_sha256": sha256(out / "pool.jsonl"),
    }
    write_json(out / "build_report.json", report)
    log_event(out, "build", questions=len(pool), dropped=len(dropped), pool_sha256=report["pool_sha256"],
              annotators=annotators)
    print(json.dumps({k: report[k] for k in ("respondents", "age_groups", "questions", "dropped")}, ensure_ascii=False,
                     indent=1))
    print(f"\nphiếu gán nhãn: {', '.join(f'annotation_{a}.xlsx' for a in annotators)} trong {out}")


# ---------------------------------------------------------------- freeze

def parse_groups(value) -> list[str]:
    return sorted({g.strip() for g in re.split(r"[;,\s]+", str(value or "")) if g.strip()})


def read_annotation(path: Path) -> dict[str, dict]:
    import openpyxl
    ws = openpyxl.load_workbook(path, read_only=True)["Gan nhan"]
    rows = list(ws.iter_rows(values_only=True))
    idx = {h: i for i, h in enumerate(rows[0])}
    out, errors = {}, []
    for row in rows[1:]:
        if not row[idx["id"]]:
            continue
        rec = {"category": (row[idx["category"]] or "").strip() or None, "groups": parse_groups(row[idx["groups"]]),
               "form": (row[idx["form"]] or "").strip() or None, "drop": (row[idx["drop"]] or "").strip() or None,
               "note": row[idx["note"]]}
        qid = row[idx["id"]]
        if not rec["drop"]:
            if rec["category"] not in CATEGORIES:
                errors.append(f"{qid}: category '{rec['category']}'")
            if rec["form"] not in FORMS:
                errors.append(f"{qid}: form '{rec['form']}'")
            if rec["category"] == "in_kb" and (not rec["groups"] or set(rec["groups"]) - set(GROUPS)):
                errors.append(f"{qid}: groups {rec['groups']}")
        if rec["category"] != "in_kb":
            rec["groups"] = []
        out[qid] = rec
    if errors:
        raise SystemExit(f"{path.name}: {len(errors)} ô chưa hợp lệ, ví dụ: " + "; ".join(errors[:10]))
    return out


def cohen_kappa(a: list, b: list) -> float | None:
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return round((po - pe) / (1 - pe), 4) if pe < 1 else 1.0


def cmd_freeze(args):
    folder = args.dir
    pool = read_jsonl(folder / "pool.jsonl")
    report = json.loads((folder / "build_report.json").read_text(encoding="utf-8"))
    agreement, final = None, {}
    if args.provisional:
        final = {q["id"]: {**provisional_label(q), "drop": None} for q in pool}
        method = "provisional (survey column / existing crawl labels)"
    else:
        names = report["annotators"]
        if len(names) != 2:
            raise SystemExit("cần đúng hai người gán nhãn (build --annotators A1,A2)")
        a, b = (read_annotation(folder / f"annotation_{n}.xlsx") for n in names)
        missing = [q["id"] for q in pool if q["id"] not in a or q["id"] not in b]
        if missing:
            raise SystemExit(f"thiếu nhãn cho {len(missing)} câu, ví dụ {missing[:5]}")
        ids = [q["id"] for q in pool]
        both = [i for i in ids if not a[i]["drop"] and not b[i]["drop"]]
        agreement = {
            "annotators": names, "n": len(ids), "n_both_kept": len(both),
            "category": {"raw": round(sum(a[i]["category"] == b[i]["category"] for i in both) / len(both), 4),
                         "kappa": cohen_kappa([a[i]["category"] for i in both], [b[i]["category"] for i in both]),
                         "confusion": dict(Counter(f"{a[i]['category']}|{b[i]['category']}" for i in both))},
            "form": {"raw": round(sum(a[i]["form"] == b[i]["form"] for i in both) / len(both), 4),
                     "kappa": cohen_kappa([a[i]["form"] for i in both], [b[i]["form"] for i in both])},
            "groups_exact_when_both_in_kb": None,
            "drop": {"either": sum(bool(a[i]["drop"] or b[i]["drop"]) for i in ids),
                     "both": sum(bool(a[i]["drop"] and b[i]["drop"]) for i in ids)},
        }
        in_kb = [i for i in both if a[i]["category"] == b[i]["category"] == "in_kb"]
        if in_kb:
            agreement["groups_exact_when_both_in_kb"] = round(sum(a[i]["groups"] == b[i]["groups"] for i in in_kb)
                                                              / len(in_kb), 4)
        resolved = {}
        if args.resolved:
            import openpyxl
            ws = openpyxl.load_workbook(args.resolved, read_only=True).worksheets[0]
            rows = list(ws.iter_rows(values_only=True))
            idx = {h: k for k, h in enumerate(rows[0])}
            for row in rows[1:]:
                if row[idx["id"]]:
                    resolved[row[idx["id"]]] = {"category": row[idx["final_category"]],
                                                "groups": parse_groups(row[idx["final_groups"]]),
                                                "form": row[idx["final_form"]], "drop": row[idx["final_drop"]] or None}
        conflicts = []
        for i in ids:
            x, y = a[i], b[i]
            same = (x["category"], x["groups"], x["form"], bool(x["drop"])) == (y["category"], y["groups"], y["form"],
                                                                                bool(y["drop"]))
            if same:
                final[i] = {k: x[k] for k in ("category", "groups", "form", "drop")}
            elif i in resolved:
                final[i] = resolved[i]
            else:
                conflicts.append(i)
        write_json(folder / "labeling_agreement.json", {"created_at": now(), **agreement})
        if conflicts:
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.append(["id", "question", f"{names[0]}_category", f"{names[1]}_category", f"{names[0]}_groups",
                       f"{names[1]}_groups", f"{names[0]}_form", f"{names[1]}_form", f"{names[0]}_drop",
                       f"{names[1]}_drop", "final_category", "final_groups", "final_form", "final_drop"])
            qtext = {q["id"]: q["question"] for q in pool}
            for i in conflicts:
                ws.append([i, qtext[i], a[i]["category"], b[i]["category"], ";".join(a[i]["groups"]),
                           ";".join(b[i]["groups"]), a[i]["form"], b[i]["form"], a[i]["drop"], b[i]["drop"],
                           "", "", "", ""])
            ws.column_dimensions["B"].width = 80
            path = folder / "label_conflicts.xlsx"
            if args.resolved and args.resolved.resolve() == path.resolve():
                path = folder / "label_conflicts_remaining.xlsx"
            wb.save(path)
            log_event(folder, "label_conflicts", n=len(conflicts), kappa_category=agreement["category"]["kappa"])
            print(json.dumps(agreement, ensure_ascii=False, indent=1))
            raise SystemExit(f"{len(conflicts)} câu lệch nhãn: hai người thống nhất, điền cột final_* trong {path.name} "
                             f"rồi chạy lại với --resolved {path}")
        method = "two independent annotators, disagreements resolved by discussion"

    questions = []
    for q in pool:
        lab = final[q["id"]]
        if lab.get("drop"):
            continue
        rec = {"id": q["id"], "question": q["question"], "category": lab["category"],
               "groups": lab["groups"] if lab["category"] == "in_kb" else [], "form": lab["form"],
               "source": q["source"], "split": q["split"]}
        for k in ("respondent", "age_group", "asked_under", "url", "source_label"):
            if q.get(k) is not None:
                rec[k] = q[k]
        questions.append(rec)
    write_jsonl(folder / "questions.jsonl", questions)
    main = [q for q in questions if q["split"] == "main"]
    in_kb = [q for q in main if q["category"] == "in_kb"]
    per_group = Counter(g for q in in_kb for g in q["groups"])
    checks = {"total_main": len(main), "in_kb_main": len(in_kb), "in_kb_per_group": {g: per_group[g] for g in GROUPS},
              "ok_total_150_200": 150 <= len(main), "ok_in_kb_ge_120": len(in_kb) >= 120,
              "ok_each_group_ge_15": all(per_group[g] >= 15 for g in GROUPS)}
    freeze = {
        "frozen_at": now(), "provisional": bool(args.provisional), "label_method": method,
        "questions_file": "questions.jsonl", "questions_sha256": sha256(folder / "questions.jsonl"),
        "pool_sha256": report["pool_sha256"], "repo": git_state(),
        "form_seed": args.form_seed,
        "counts": {"by_split": dict(Counter(q["split"] for q in questions)),
                   "main_by_category": dict(Counter(q["category"] for q in main)),
                   "main_by_form": dict(Counter(q["form"] for q in main)),
                   "main_by_source": dict(Counter(q["source"] for q in main)),
                   "dropped_by_annotators": sum(bool(final[q['id']].get('drop')) for q in pool)},
        "sample_size_checks": checks,
        "labeling_agreement": agreement and {k: agreement[k] for k in ("category", "form", "groups_exact_when_both_in_kb")},
        "rule": "Sau mốc này không sửa prompt, mô hình hay tham số dựa trên kết quả của bộ câu hỏi này.",
    }
    write_json(folder / "freeze.json", freeze)
    log_event(folder, "freeze", questions_sha256=freeze["questions_sha256"], provisional=freeze["provisional"],
              n=len(questions))
    print(json.dumps(freeze, ensure_ascii=False, indent=1))
    if not all(v for k, v in checks.items() if k.startswith("ok_")):
        print("chú ý: cỡ mẫu chưa đạt mục 2 của kế hoạch (xem sample_size_checks); kế hoạch yêu cầu khảo sát thêm, không "
              "tự viết bù")
    print(f"\nFROZEN_SHA256 cho notebook: {freeze['questions_sha256']}")


# ---------------------------------------------------------------- push

def cmd_push(args):
    from huggingface_hub import CommitOperationAdd, HfApi
    folder = args.dir
    freeze = {}
    if (folder / "freeze.json").exists():
        freeze = json.loads((folder / "freeze.json").read_text(encoding="utf-8"))
        if sha256(folder / "questions.jsonl") != freeze["questions_sha256"]:
            raise SystemExit("questions.jsonl đã bị sửa sau khi chốt (sha256 khác freeze.json): chạy lại freeze")
    api = HfApi()
    repo = f"{api.whoami()['name']}/{args.repo_name}"
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:
        raise SystemExit(f"dataset {repo} đang công khai: chuyển sang Private rồi chạy lại")
    names = ["pilot.jsonl", "build_report.json", "events.jsonl"]
    if freeze:
        names += ["questions.jsonl", "freeze.json", "labeling_agreement.json"]
    ops = [CommitOperationAdd(f"expert_eval/questions/{n}", str(folder / n)) for n in names if (folder / n).exists()]
    message = (f"expert eval: freeze questions sha256 {freeze['questions_sha256'][:12]}" if freeze
               else "expert eval: pilot questions (before freeze)")
    info = api.create_commit(repo, repo_type="dataset", operations=ops, commit_message=message,
                             commit_description=json.dumps({k: freeze[k] for k in ("frozen_at", "provisional",
                                                                                   "questions_sha256", "repo")}
                                                           if freeze else {"pilot_only": True}))
    log_event(folder, "push", repo=repo, hf_commit=info.oid, questions_sha256=freeze.get("questions_sha256"))
    print(f"đã đẩy lên https://huggingface.co/datasets/{repo}/tree/main/expert_eval/questions (commit {info.oid})")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Chuẩn bị và chốt bộ câu hỏi cho đánh giá bằng chuyên gia")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--survey", type=Path, required=True, help="file .xlsx phản hồi khảo sát")
    b.add_argument("--crawl", type=Path, help="questions_labeled.jsonl của bộ câu hỏi thu thập")
    b.add_argument("--out", type=Path, default=Path("reports/expert_eval/questions"))
    b.add_argument("--annotators", default="A1,A2", help="mã hai người gán nhãn, cách nhau bởi dấu phẩy")
    b.add_argument("--pilot", type=int, default=20, help="số câu khảo sát giữ riêng để chạy thử hệ C")
    b.add_argument("--calibration", type=int, default=10, help="số câu khảo sát giữ riêng để nha sĩ chấm thử")
    b.add_argument("--seed", type=int, default=SEED)
    f = sub.add_parser("freeze")
    f.add_argument("--dir", type=Path, default=Path("reports/expert_eval/questions"))
    f.add_argument("--resolved", type=Path, help="label_conflicts.xlsx đã điền cột final_*")
    f.add_argument("--provisional", action="store_true", help="dùng nhãn tạm, chỉ để chạy thử")
    f.add_argument("--form-seed", type=int, default=SEED, help="hạt giống xáo phiếu chấm, ghi vào freeze.json")
    p = sub.add_parser("push")
    p.add_argument("--dir", type=Path, default=Path("reports/expert_eval/questions"))
    p.add_argument("--repo-name", default="dental-system-eval")
    args = ap.parse_args()
    {"build": cmd_build, "freeze": cmd_freeze, "push": cmd_push}[args.cmd](args)


if __name__ == "__main__":
    main()
