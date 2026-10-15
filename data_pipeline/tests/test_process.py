import dataclasses
import json
from collections import Counter
from types import SimpleNamespace

import pytest

from dental_data.pipeline import process
from dental_data.pipeline.process import runner
from dental_data.pipeline.process.chunk import chunk_doc, select_chunks, split_long, split_sentences
from dental_data.pipeline.process.clean import clean_sections, normalize, prepare
from dental_data.pipeline.process.dedup import dedup_chunks, dedup_docs
from dental_data.pipeline.process.filtering import doc_topics, reject_reason, trim_off_topic_body, verified_topics
from dental_data.sources import REGISTRY
from dental_data.storage import read_jsonl
from dental_data.topics import TopicConfigError, load_topics


def epmc(title, abstract, topics=("sau-rang",), **kw):
    return {"id": kw.pop("id", "epmc-MED-1"), "source": "europepmc", "url": "u", "title": title, "lang": "en",
            "license": "cc by", "topics": list(topics), "mesh_terms": kw.pop("mesh", []), "keywords": [],
            "sections": [{"heading": title, "level": 1, "text": ""},
                         {"heading": "Abstract", "level": 2, "text": abstract}], **kw}


def test_doc_topics_adds_topics_from_title_and_mesh(topics):
    r = epmc("Dentin hypersensitivity after periodontal therapy", "x", topics=["viem-loi"], mesh=["Halitosis"])
    assert doc_topics(r, topics) == ["viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]


@pytest.mark.parametrize("abstract, rejected", [
    ("Calcium intake in pregnancy. Secondary outcome: caries.", True),
    ("Calcium intake in pregnancy reduced caries. Caries incidence fell.", False),
])
def test_reject_off_topic_europepmc(topics, by_id, abstract, rejected):
    r = epmc("Calcium supplementation during pregnancy", abstract)
    assert (reject_reason(r, by_id["sau-rang"], topics, min_hits=2) is not None) == rejected


def test_doc_about_other_topic_belongs_to_that_topic_only(topics, by_id):
    # tìm được qua truy vấn của sâu răng nhưng chỉ nói về hôi miệng: loại khỏi dataset sâu răng, giữ ở hôi miệng
    r = epmc("Halitosis: a review", "Bad breath.", topics=["sau-rang"])
    assert "sau-rang" in reject_reason(r, by_id["sau-rang"], topics, min_hits=2)
    assert reject_reason(r, by_id["hoi-mieng"], topics, min_hits=2) is None


def test_reject_empty_doc(topics, by_id):
    r = {**epmc("Caries", ""), "sections": []}
    assert "nội dung" in reject_reason(r, by_id["sau-rang"], topics, min_hits=2)


def msd_doc():
    return prepare({"id": "msd-sau-rang", "source": "msd", "url": "u", "title": "Sâu răng.", "lang": "vi",
                    "license": "Bản quyền Merck", "topics": ["sau-rang"], "sections": [
                        {"heading": "Sâu răng", "level": 1, "text": "Sâu răng là bệnh phổ biến. " * 30},
                        {"heading": "Triệu chứng", "level": 2, "text": "Răng ê buốt khi uống lạnh. " * 30},
                        {"heading": "Tài liệu tham khảo", "level": 2, "text": "1. Smith"}]})


def test_prepare_normalizes_title():
    r = msd_doc()
    assert r["title"] == "Sâu răng" and r["topics"] == ["sau-rang"]


def test_chunk_topics(topics):
    r = msd_doc()
    stats = Counter()
    r["sections"] = clean_sections(r, keep_methods=False, stats=stats)
    assert stats["mục tham khảo / hành chính"] == 1
    chunks = chunk_doc(r, topics, max_chars=1600, min_chars=400, overlap=200)
    by_heading = {c["heading"]: c["topics"] for c in chunks}
    assert by_heading[""] == ["sau-rang"]
    assert by_heading["Triệu chứng"] == ["sau-rang", "e-buot"]
    assert all(c["id"].startswith("msd-sau-rang#") and len(c["hash"]) == 16 for c in chunks)
    assert all("embed_text" in c for c in chunks)
    assert chunks[0]["embed_text"] == f"{r['title']}\n{chunks[0]['text']}"
    assert chunks[1]["embed_text"] == f"{r['title']} > Triệu chứng\n{chunks[1]['text']}"


def test_split_long_respects_max_chars():
    text = " ".join(f"Câu số {i} nói về sâu răng." for i in range(200))
    pieces = split_long(text, max_chars=300, overlap=60)
    assert len(pieces) > 1 and all(len(p) <= 300 for p in pieces)



def test_split_sentences_keeps_abbreviations():
    para = ("S. mutans and P. gingivalis were found (Smith et al. 2019). Fluoride, e.g. varnish, vs. placebo helped. "
            "Caries fell; p < 0.05. Fig. 2 shows this. Next sentence.")
    assert split_sentences(para) == [
        "S. mutans and P. gingivalis were found (Smith et al. 2019).", "Fluoride, e.g. varnish, vs. placebo helped.",
        "Caries fell;", "p < 0.05.", "Fig. 2 shows this.", "Next sentence."]


def test_split_long_does_not_start_piece_inside_species_name():
    text = " ".join(f"Sample {i} carried S. mutans at high levels in the plaque biofilm." for i in range(60))
    pieces = split_long(text, max_chars=300, overlap=80)
    assert len(pieces) > 1 and not any(p.startswith("mutans") for p in pieces)


def test_split_sentences_keeps_numeric_ranges_after_semicolon():
    assert split_sentences("Arginine reduced pain (2.22; 1.45-2.99). Placebo did not; however, both were safe.") == [
        "Arginine reduced pain (2.22; 1.45-2.99).", "Placebo did not;", "however, both were safe."]


def test_split_long_overlap_starts_at_sentence():
    text = " ".join(f"Group {i} improved; however, effect {i} was small and varied between the included trials."
                    for i in range(30))
    pieces = split_long(text, max_chars=300, overlap=120)
    assert len(pieces) > 1 and not any(p[:1].islower() for p in pieces[1:])


def doc_with_sections(title, sections, **kw):
    return {"id": "epmc-MED-9", "source": "europepmc", "url": "u", "lang": "en", "license": "x",
            "topics": ["sau-rang"], "title": title, "sections": sections, **kw}


def test_chunk_passage_has_title_and_heading():
    title = "Fluoride varnish for early childhood caries"
    r = doc_with_sections(title, [{"heading": "Results > Primary outcome", "level": 3,
                                   "text": "Varnish reduced caries in children. " * 5}])
    c = chunk_doc(r, [], max_chars=1600, min_chars=400, overlap=200)[0]
    assert c["passage"] == f"{title}\nResults > Primary outcome\n{c['text']}"
    assert c["passage_chars"] == len(c["passage"]) and c["chars"] == len(c["text"])


def test_chunk_passage_without_heading(topics):
    r = msd_doc()
    r["sections"] = clean_sections(r, keep_methods=False, stats=Counter())
    c = next(c for c in chunk_doc(r, topics, max_chars=1600, min_chars=400, overlap=200) if not c["heading"])
    assert c["passage"] == f"Sâu răng\n{c['text']}"


@pytest.mark.parametrize("title", [
    "Fluoride varnish for early childhood caries: a randomized controlled trial in kindergartens",
    "Caries " * 90,  # tiêu đề dài hơn 1/4 max_chars: phần đầu bị rút gọn
])
def test_chunk_passages_fit_max_chars(title):
    sentences = [f"Sentence {i} reports caries outcomes in children aged {i % 12} years." for i in range(40)]
    sections = [{"heading": "Introduction", "level": 2, "text": " ".join(sentences[:3])}]
    sections += [{"heading": f"Results > Outcome {k}", "level": 3, "text": " ".join(sentences[k * 4:k * 4 + 3 + k])}
                 for k in range(6)]
    sections += [{"heading": "Discussion", "level": 2, "text": " ".join(sentences)},
                 {"heading": "Conclusion", "level": 2, "text": "Varnish works."}]  # phần dư ngắn cuối bài
    chunks = chunk_doc(doc_with_sections(title.strip(), sections), [], max_chars=600, min_chars=200, overlap=100)
    assert len(chunks) > 3
    assert all(c["passage_chars"] == len(c["passage"]) <= 600 for c in chunks)
    assert all(c["passage"].endswith(c["text"]) for c in chunks)


def test_dedup_by_doi_merges_topics():
    a = epmc("Review A", "x", topics=["sau-rang"], id="epmc-MED-1", doi="10.1002/14651858.CD1.pub2", year="2019")
    b = epmc("Review A (update)", "x", topics=["e-buot"], id="epmc-MED-2", doi="10.1002/14651858.CD1.pub3",
             year="2023")
    kept, dropped = dedup_docs([a, b])
    assert [r["id"] for r in kept] == ["epmc-MED-2"]
    assert kept[0]["topics"] == ["sau-rang", "e-buot"]
    assert dropped[0][1] == "trùng với epmc-MED-2"


def test_dedup_same_title_different_content_kept():
    # ba bài "Halitosis." khác tạp chí, khác năm, nội dung khác nhau: không phải bản trùng
    a = epmc("Halitosis.", "Oral malodour originates mainly from tongue coating bacteria and volatile sulfur compounds.",
             id="epmc-MED-1", year="2003")
    b = epmc("Halitosis", "This systematic review assesses mouthrinses and tongue scraping for chronic bad breath.",
             id="epmc-MED-2", year="2021")
    kept, dropped = dedup_docs([a, b])
    assert [r["id"] for r in kept] == ["epmc-MED-1", "epmc-MED-2"] and dropped == []


def test_dedup_same_title_copublication_merged():
    # cùng bài đăng đồng thời ở hai tạp chí (J Clin Periodontol / J Periodontol): gộp, hợp nhất nhãn
    text = "Plaque-induced gingivitis is defined as an inflammatory lesion resulting from interactions between " \
           "the dental plaque biofilm and the host immune-inflammatory response. " * 3
    a = epmc("Plaque-induced gingivitis: case definition", text, topics=["viem-loi"], id="epmc-MED-1", year="2018")
    b = epmc("Plaque-induced gingivitis: Case definition.", text + " Extra sentence.", topics=["viem-quanh-rang"],
             id="epmc-MED-2", year="2018")
    kept, dropped = dedup_docs([a, b])
    assert len(kept) == 1 and len(dropped) == 1
    assert kept[0]["topics"] == ["viem-loi", "viem-quanh-rang"]


def test_normalize_drops_direction_marks():
    assert normalize("‎‎Canxi là thành phần‏ quan trọng") == "Canxi là thành phần quan trọng"


def test_dedup_chunks_keeps_first():
    chunks = [{"id": "a#000", "text": "Sâu răng."}, {"id": "b#000", "text": "sâu  RĂNG"}, {"id": "b#001", "text": "x"}]
    kept, n = dedup_chunks(chunks)
    assert [c["id"] for c in kept] == ["a#000", "b#001"] and n == 1


def test_verified_topics_drops_labels_without_evidence(topics):
    # nhãn từ truy vấn (viem-loi) và MeSH (hoi-mieng) không được abstract nhắc tới -> bỏ; nhãn từ tiêu đề giữ
    r = epmc("Dentin hypersensitivity after scaling", "Pain on cold stimuli.", topics=["viem-loi"], mesh=["Halitosis"])
    assert verified_topics(r, topics, min_hits=2) == ["e-buot"]
    # MeSH khớp + abstract nhắc một lần -> giữ
    r = epmc("Vitamins and oral health", "Vitamin D may reduce caries risk.", topics=[], mesh=["Dental Caries"])
    assert verified_topics(r, topics, min_hits=2) == ["sau-rang"]


def test_reject_when_only_mesh_matches(topics, by_id):
    r = epmc("Vitamin D, infections and immunity", "Vitamin D and COVID-19.", mesh=["Dental Caries"])
    assert reject_reason(r, by_id["sau-rang"], topics, min_hits=2).startswith("lạc đề")


def fulltext(title, body, n=1):
    r = epmc(title, "Caries is common. Caries prevention matters.", has_fulltext=True)
    r["sections"] += [{"heading": f"Discussion {i}", "level": 2, "text": body} for i in range(n)]
    return r


def test_trim_off_topic_body(topics):
    r = fulltext("Calcium orthophosphates", "Calcium phosphates occur in bone. " * 200)
    assert trim_off_topic_body(r, topics, min_density=5) and [s["heading"] for s in r["sections"]] == ["Abstract"]
    r = fulltext("Streptococcus mutans biofilms", "S. mutans drives caries and enamel demineralization. " * 50)
    assert not trim_off_topic_body(r, topics, min_density=5)
    r = fulltext("Dental caries", "Calcium phosphates occur in bone. " * 200)  # tiêu đề đúng nhóm: không cắt
    assert not trim_off_topic_body(r, topics, min_density=5)


def test_select_chunks_filters_and_caps(topics):
    def c(i, heading, text):
        return {"id": f"d#{i:03d}", "heading": heading, "text": text}
    chunks = [c(0, "Abstract", "Smoking and bone."), c(1, "Discussion", "Smoking harms bone."),
              c(2, "Discussion", "Smoking worsens periodontitis."), c(3, "Results", "Caries and periodontitis rise.")]
    stats = Counter()
    off = fulltext("Tobacco smoking and musculoskeletal health", "")
    kept = select_chunks(off, chunks, topics, max_chunks=0, stats=stats)
    assert [x["id"] for x in kept] == ["d#000", "d#002", "d#003"]
    # giới hạn 2 đoạn: abstract + đoạn nhắc nhóm nhiều nhất, theo thứ tự trong bài
    kept = select_chunks(fulltext("Periodontitis review", ""), chunks, topics, max_chunks=2, stats=stats)
    assert [x["id"] for x in kept] == ["d#000", "d#003"]
    assert select_chunks(epmc("X", "y"), chunks, topics, max_chunks=1, stats=stats) == chunks  # bài chỉ có abstract


def test_msd_toc_lines_removed():
    r = prepare({"id": "msd-x", "source": "msd", "url": "u", "title": "Sâu răng", "lang": "vi", "license": "x",
                 "topics": [], "sections": [{"heading": "Sâu răng", "level": 1,
                                             "text": "Sâu răng là bệnh.\n- Căn nguyên |\n- Triệu chứng và Dấu hiệu |"}]})
    assert clean_sections(r, keep_methods=False, stats=Counter())[0]["text"] == "Sâu răng là bệnh."


def test_source_heading_hooks_skip_admin_and_method_sections():
    # biến thể tiêu đề riêng của Europe PMC (dấu nháy cong, mục phương pháp của Cochrane) khai báo trong package nguồn
    r = prepare(epmc("Fluoride varnish", "Varnish prevents caries."))
    r["sections"] += [{"heading": "Authors’ contributions", "level": 2, "text": "AB wrote the paper."},
                      {"heading": "Data collection and analysis", "level": 2, "text": "Two authors screened."},
                      {"heading": "Authors' conclusions", "level": 2, "text": "Varnish works."}]
    stats = Counter()
    kept = [s["heading"] for s in clean_sections(r, keep_methods=False, stats=stats)]
    assert kept == ["Abstract", "Authors' conclusions"]
    assert stats["mục tham khảo / hành chính"] == 1 and stats["mục phương pháp (Europe PMC)"] == 1
    kept = [s["heading"] for s in clean_sections(r, keep_methods=True, stats=Counter())]
    assert "Data collection and analysis" in kept and "Authors’ contributions" not in kept


@pytest.mark.parametrize("source", list(REGISTRY))
def test_clean_sections_runs_for_every_source(source):
    # hook của nguồn (clean_text, PROCESS_*_HEADINGS) không được trùng tên với hằng số khác của module nguồn
    r = prepare({"id": f"{source}-x", "source": source, "url": "u", "title": "Sâu răng", "lang": "vi", "license": "x",
                 "topics": [], "sections": [{"heading": "Điều trị", "level": 2, "text": "Trám răng sâu."}]})
    assert clean_sections(r, keep_methods=False, stats=Counter())[0]["heading"] == "Điều trị"


# ---------- tham số [process] của nhóm ----------

def cli_args(**given):
    """Tham số dòng lệnh: không truyền = None (dùng cấu hình nhóm / mặc định)."""
    return SimpleNamespace(**{k: given.get(k) for k in process.DEFAULTS})


def test_params_default_then_config_then_cli(by_id):
    t = dataclasses.replace(by_id["e-buot"], process={"max_chars": 1200, "keep_methods": True})
    assert process.resolve_params(t, cli_args()) == {**process.DEFAULTS, "max_chars": 1200, "keep_methods": True}
    p = process.resolve_params(t, cli_args(max_chars=900, keep_methods=False))
    assert p["max_chars"] == 900 and p["keep_methods"] is False  # dòng lệnh thắng cấu hình


@pytest.mark.parametrize("cfg, msg", [
    ({"max_char": 1200}, "không có tham số max_char"),
    ({"max_chars": "1200"}, "max_chars = '1200' không hợp lệ"),
    ({"max_chars": -1}, "không hợp lệ"),
    ({"max_chars": 1.5}, "không hợp lệ"),
    ({"min_body_density": True}, "không hợp lệ"),
    ({"keep_methods": 1}, "không hợp lệ"),
])
def test_params_reject_bad_config(by_id, cfg, msg):
    t = dataclasses.replace(by_id["e-buot"], process=cfg)
    with pytest.raises(TopicConfigError, match=msg):
        process.resolve_params(t, cli_args())


def test_params_accept_int_for_float(by_id):
    t = dataclasses.replace(by_id["e-buot"], process={"min_body_density": 3})
    assert process.resolve_params(t, cli_args())["min_body_density"] == 3


# ---------- chạy cả một nhóm ----------

@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "topic_source_path", lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    monkeypatch.setattr(runner, "topic_processed_dir", lambda tid: tmp_path / tid / "processed")
    return tmp_path


def write_source(data_dir, tid, name, docs):
    path = data_dir / tid / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in docs), encoding="utf-8")


def test_process_topic_writes_topic_folder(topics, by_id, data_dir, capsys):
    msd = {"id": "msd-hoi", "source": "msd", "url": "u", "title": "Hơi thở hôi", "lang": "vi", "license": "x",
           "topics": ["hoi-mieng"], "crawl_commit": "abc1234", "sections": [{"heading": "Hơi thở hôi", "level": 1,
                                                  "text": "Hôi miệng thường do vi khuẩn ở lưỡi. " * 20}]}
    on = epmc("Halitosis treatment", "Halitosis is common. Bad breath.", topics=["hoi-mieng"], id="epmc-MED-1",
              doi="10.1/a.pub2")
    dup = epmc("Halitosis treatment, update", "Halitosis.", topics=["hoi-mieng"], id="epmc-MED-2", doi="10.1/a.pub3",
               year="2024")
    off = epmc("Dental caries in children", "Caries is common. Caries risk.", topics=["hoi-mieng"], id="epmc-MED-3")
    write_source(data_dir, "hoi-mieng", "msd", [msd])
    write_source(data_dir, "hoi-mieng", "europepmc", [on, dup, off])

    out = process.process_topic(by_id["hoi-mieng"], topics, dict(process.DEFAULTS))
    assert out == data_dir / "hoi-mieng" / "processed"
    docs = read_jsonl(out / "documents.jsonl")
    assert [d["id"] for d in docs] == ["msd-hoi", "epmc-MED-2"]  # msd trước (thứ tự nguồn), bản Cochrane mới hơn
    rejected = {r["id"]: r["reason"] for r in read_jsonl(out / "rejected.jsonl")}
    assert rejected["epmc-MED-3"].startswith("lạc đề") and rejected["epmc-MED-1"] == "trùng với epmc-MED-2"
    chunks = read_jsonl(out / "chunks.jsonl")
    assert chunks and all("translatable" not in c for c in chunks)
    assert (out / "chunks.csv").exists()
    report = json.loads((out / "process_report.json").read_text(encoding="utf-8"))
    assert report["topic"] == "hoi-mieng" and report["params"]["max_chars"] == 1600
    assert report["crawl_commits"] == {"msd": {"abc1234": 1}, "europepmc": {"(không rõ)": 3}}
    assert report["source_config"] == dict(by_id["hoi-mieng"].sources) and "process_commit" in report
    assert not (data_dir / "sau-rang").exists()  # nhóm khác không bị đụng
    assert "[skip] chưa có" in capsys.readouterr().out  # medlineplus được bật nhưng chưa crawl


def test_process_topic_normalizes_all_caps_title(topics, by_id, data_dir):
    msd = {"id": "msd-hoi", "source": "msd", "url": "u", "title": "HƠI THỞ HÔI VÀ VSC", "lang": "vi", "license": "x",
           "topics": ["hoi-mieng"], "sections": [{"heading": "NGUYÊN NHÂN GÂY HÔI MIỆNG", "level": 2,
                                                  "text": "Hôi miệng do hợp chất VSC từ vi khuẩn ở lưỡi. " * 20}]}
    write_source(data_dir, "hoi-mieng", "msd", [msd])
    out = process.process_topic(by_id["hoi-mieng"], topics, dict(process.DEFAULTS))
    c = read_jsonl(out / "chunks.jsonl")[0]
    assert c["title"] == "Hơi thở hôi và VSC" and c["heading"] == "Nguyên nhân gây hôi miệng"
    assert c["passage"].startswith("Hơi thở hôi và VSC\nNguyên nhân gây hôi miệng\n")


def test_process_topic_without_data(topics, by_id, data_dir, capsys):
    assert process.process_topic(by_id["e-buot"], topics, dict(process.DEFAULTS)) is None
    assert "e-buot: chưa có dữ liệu crawl" in capsys.readouterr().out
