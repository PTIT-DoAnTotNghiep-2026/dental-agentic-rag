"""Nạp tự động các đoạn bằng chứng Tool 2 đã qua bước CHECK vào `dental_clinic_knowledge` ở trạng thái `quarantined`.

Chỉ nạp đoạn có `tool == 'tool2'`, từ các câu trả lời lành tính (`safety == 'none'`) đạt `check_verdict == 'sufficient'`.
Mỗi đoạn bắt buộc mang đầy đủ chứng cứ nguồn gốc theo ràng buộc `chk_dck_ingested_provenance` của `init.sql`:
`ext_id_type`, `ext_id`, `content_hash`, `ingested_at`, và `metadata.license`.
Quản trị viên duyệt (`active`) thì đoạn mới được nhúng vector và đưa vào Tool 1.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

from .config import DISEASE_GROUPS

MIN_INGEST_CHARS = 80
MAX_CHUNK_ID_LEN = 255

SOURCE_LICENSES = {
    "openfda": "Public Domain (FDA)",
    "dailymed": "Public Domain (NLM DailyMed)",
    "pubmed": "PubMed Abstract (NLM)",
    "statpearls": "CC BY-NC-ND 4.0 (NCBI StatPearls)",
    "europepmc": "Europe PMC Open Access",
    "medlineplus": "ODbL 1.0 (NLM MedlinePlus)",
    "medlineplus_connect": "ODbL 1.0 (NLM MedlinePlus Connect)",
}


def _norm_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _extract_provenance(passage: dict) -> tuple[str, str, str, str | None]:
    raw_id = str(passage.get("id") or "")
    src = str(passage.get("src") or "tool2").lower()
    url = passage.get("url")
    lic = SOURCE_LICENSES.get(src, "Open Medical API (NLM/EBI)")

    if src == "openfda":
        base = raw_id.removeprefix("openfda-").split("#")[0] or raw_id
        return "openfda_set_id", base, lic, url
    if src == "dailymed":
        base = raw_id.removeprefix("dailymed-").split("#")[0] or raw_id
        return "dailymed_set_id", base, lic, url
    if src in ("pubmed", "statpearls") or raw_id.startswith("pubmed-"):
        pmid = raw_id.removeprefix("pubmed-").split("#")[0] or raw_id
        return "pmid", pmid, lic, url or (f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid.isdigit() else None)
    if src == "europepmc":
        eid = raw_id.removeprefix("europepmc-").split("#")[0] or raw_id
        return "europepmc_id", eid, lic, url
    if src in ("medlineplus", "medlineplus_connect"):
        ext = url or raw_id.removeprefix("medlineplus-connect-").removeprefix("medlineplus-") or raw_id
        return "medlineplus_url", ext, lic, url or (ext if str(ext).startswith("http") else None)
    return "api_id", raw_id or "unknown", lic, url


def _make_chunk_id(raw_id: str, content_hash: str) -> str:
    """Tạo chunk_id có hậu tố #<hash8> (khớp quy ước pmid-123#a1b2c3d4 trong init.sql), tránh va chạm khi hai câu
    hỏi trích hai cửa sổ khác nhau từ cùng một nhãn thuốc dài."""
    suffix = "#" + content_hash[:8]
    base = re.sub(r"\s+", "-", (raw_id or "api").strip())
    max_base = MAX_CHUNK_ID_LEN - len(suffix)
    if len(base) > max_base:
        base = base[:max_base]
    return f"{base}{suffix}"


def build_ingested_record(passage: dict, route: dict, check_verdict: str) -> dict | None:
    """Dựng bản ghi sẵn sàng ghi vào `dental_clinic_knowledge` (trạng thái `quarantined`), hoặc None nếu không hợp lệ."""
    if passage.get("tool") != "tool2":
        return None
    if route.get("safety") != "none" or check_verdict != "sufficient":
        return None
    text = (passage.get("text") or "").strip()
    if len(text) < MIN_INGEST_CHARS:
        return None

    ext_id_type, ext_id, lic, url = _extract_provenance(passage)
    content_hash = _norm_hash(text)
    chunk_id = _make_chunk_id(str(passage.get("id") or f"{passage.get('src', 'api')}-{ext_id}"), content_hash)
    title = passage.get("title") or (text.split("\n", 1)[0][:200] if "\n" in text else None)
    topics = [g for g in (route.get("groups") or []) if g in DISEASE_GROUPS]
    metadata = {"license": lic, **({"url": url} if url else {}),
                **({"meta": passage["meta"]} if passage.get("meta") else {})}
    ingest_meta = {
        "api": passage.get("src") or "tool2",
        "api_query": route.get("query_en") or route.get("query_vi"),
        "check_verdict": check_verdict,
        "route_groups": topics,
        "topics_source": "route",
    }
    return {
        "chunk_id": chunk_id,
        "source": str(passage.get("src") or "tool2")[:50],
        "lang": passage.get("lang") if passage.get("lang") in ("vi", "en") else "en",
        "title": title,
        "heading": None,
        "text": text,
        "embed_text": text,
        "topics": topics,
        "metadata": metadata,
        "origin": "api_ingested",
        "status": "quarantined",
        "ext_id_type": ext_id_type,
        "ext_id": ext_id,
        "content_hash": content_hash,
        "ingest_meta": ingest_meta,
    }


class KBIngestor:
    """Nạp đoạn Tool 2 đã kiểm chứng vào `dental_clinic_knowledge` ở trạng thái `quarantined` (chờ admin duyệt)."""

    def __init__(self, conn):
        self.conn = conn

    def ingest_passages(self, passages: list[dict], route: dict, check_verdict: str) -> dict:
        inserted_ids: list[str] = []
        skipped = 0
        for p in passages or []:
            rec = build_ingested_record(p, route, check_verdict)
            if rec is None:
                continue
            exists = self.conn.execute(
                "SELECT 1 FROM dental_clinic_knowledge WHERE chunk_id = %s OR content_hash = %s LIMIT 1",
                (rec["chunk_id"], rec["content_hash"]),
            ).fetchone()
            if exists:
                skipped += 1
                continue
            rc = self.conn.execute(
                "INSERT INTO dental_clinic_knowledge "
                "(chunk_id, source, lang, title, heading, text, embed_text, topics, metadata, "
                " origin, status, ext_id_type, ext_id, content_hash, ingested_at, ingest_meta) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, "
                "        'api_ingested', 'quarantined', %s, %s, %s, now(), %s::jsonb) "
                "ON CONFLICT (chunk_id) DO NOTHING",
                (
                    rec["chunk_id"], rec["source"], rec["lang"], rec["title"], rec["heading"],
                    rec["text"], rec["embed_text"], rec["topics"], json.dumps(rec["metadata"], ensure_ascii=False),
                    rec["ext_id_type"], rec["ext_id"], rec["content_hash"],
                    json.dumps(rec["ingest_meta"], ensure_ascii=False),
                ),
            ).rowcount
            if rc:
                inserted_ids.append(rec["chunk_id"])
            else:
                skipped += 1
        return {"inserted": len(inserted_ids), "skipped": skipped, "chunk_ids": inserted_ids}
