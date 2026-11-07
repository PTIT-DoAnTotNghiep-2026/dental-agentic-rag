import json

from dental_data.finetune.orchestrator import kinds, tool2
from dental_data.finetune.orchestrator.tool2 import Tool2


def test_plan_routes_by_question_type():
    assert Tool2.plan("chlorhexidine mouthwash safety first trimester pregnancy", "in_kb") == "label"
    assert Tool2.plan("lidocaine maximum recommended dose", "in_kb") == "label"
    assert Tool2.plan("Giomer versus fluoride varnish sensitivity children", "in_kb") == "pubmed"
    assert Tool2.plan("olive oil periodontal disease", "in_kb") == "pubmed"  # không hỏi mục nào của nhãn
    assert Tool2.plan("chlorhexidine dose", "dental_out_of_kb") == "medlineplus"
    assert Tool2.label_sections("ibuprofen kidney adverse effects")[0][0] == "adverse_reactions"


def test_covered_rejects_unrelated_rxnorm_match():
    words = Tool2._words("ibuprofen kidney adverse effects")
    assert not Tool2._covered("kidney bean allergenic extract", words)
    assert Tool2._covered("ibuprofen", words)
    assert Tool2._covered("amoxicillin / clavulanate", Tool2._words("amoxicillin clavulanate odontogenic infection"))
    assert Tool2._covered("bisphosphonate", Tool2._words("bisphosphonates jaw bone effects"))


def label(route, product, sections, generic="CHLORHEXIDINE GLUCONATE"):
    return {"set_id": product, "openfda": {"route": [route], "product_type": [product], "generic_name": [generic],
                                           "substance_name": ["CHLORHEXIDINE GLUCONATE"]},
            **{s: [f"{s} text"] for s in sections}}


def test_label_picks_oral_label_with_requested_section(monkeypatch):
    handwash = label("TOPICAL", "HUMAN OTC DRUG", ["warnings", "dosage_and_administration"])
    rinse = label("ORAL", "HUMAN PRESCRIPTION DRUG", ["pregnancy", "warnings"], "CHLORHEXIDINE GLUCONATE 0.12% ORAL RINSE")
    t = Tool2()
    monkeypatch.setattr(t, "_json", lambda *a, **k: {"results": [handwash, rinse]})
    q = "chlorhexidine mouthwash safety first trimester pregnancy"
    out = t.label("chlorhexidine", Tool2.label_sections(q), q)
    assert [p["section"] for p in out] == ["pregnancy", "warnings"]
    assert out[0]["text"].startswith("CHLORHEXIDINE GLUCONATE 0.12% ORAL RINSE (ORAL) — Pregnancy\npregnancy text")


def test_label_avoids_combination_product(monkeypatch):
    combo = label("ORAL", "HUMAN PRESCRIPTION DRUG", ["precautions", "boxed_warning"], "OXYCODONE AND ACETAMINOPHEN")
    combo["openfda"]["substance_name"] = ["OXYCODONE HYDROCHLORIDE", "ACETAMINOPHEN"]
    single = label("ORAL", "HUMAN OTC DRUG", ["warnings"], "ACETAMINOPHEN")
    t = Tool2()
    monkeypatch.setattr(t, "_json", lambda *a, **k: {"results": [combo, single]})
    q = "acetaminophen liver disease warnings"
    assert t.label("acetaminophen", Tool2.label_sections(q), q)[0]["text"].startswith("ACETAMINOPHEN (ORAL)")


def test_fetch_falls_back_to_pubmed_without_drug(monkeypatch):
    t = Tool2()
    monkeypatch.setattr(t, "ingredient", lambda q: None)
    monkeypatch.setattr(t, "pubmed", lambda q, k=3: [{"id": "pubmed-1", "src": "pubmed", "text": "abc"}])
    got = t.fetch("acute fluoride ingestion toxicity", "in_kb")
    assert got["source"] == "pubmed" and got["passages"][0]["id"] == "pubmed-1"


def test_medlineplus_markup_to_plain_text():
    assert Tool2._plain("What is &lt;b&gt;it&lt;/b&gt;?<p>Teeth</p><ul><li>Enamel</li></ul>") == \
        "What is <b>it</b>?\nTeeth\n- Enamel"


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def route_row(seed, form, category, label_, qid=None):
    return {"messages": [{"role": "system", "content": "R"}, {"role": "user", "content": f"câu {seed} {form}"},
                         {"role": "assistant", "content": json.dumps(label_)}],
            "meta": {"task": "route", "seed_id": seed, "form": form, "category": category, "qid": qid}}


DRUG = {"safety": "none", "scope": "in_kb", "groups": ["viem-loi"], "tools": ["tool1", "tool2"], "query_vi": "x",
        "query_en": "chlorhexidine pregnancy"}
STOP = {"safety": "prescription_request", "scope": None, "groups": [], "tools": [], "query_vi": None, "query_en": None}


def test_candidates_keep_split_and_one_row_per_seed(tmp_path):
    fl = tmp_path / "finetune_llm"
    write(fl / "sft/sft_train.jsonl", [route_row("s1", "polite", "in_kb_with_drug", DRUG, "viem-loi-l1"),
                                        route_row("s1", "orig", "in_kb_with_drug", DRUG, "viem-loi-l1"),
                                        route_row("s2", "orig", "prescription_request", STOP)])
    write(fl / "sft/sft_dev.jsonl", [])
    write(fl / "test/route_test.jsonl", [route_row("s3", "orig", "drug_tool2_pure", {**DRUG, "tools": ["tool2"]})])
    rows = tool2.order(tool2.candidates(tmp_path))
    assert [(r["source_id"], r["split"], r["form"]) for r in rows] == [("s3", "test", "orig"), ("s1", "train", "orig")]


def test_export_items_put_tool1_passage_first(tmp_path, monkeypatch):
    fl = tmp_path / "finetune_llm"
    write(fl / "sft/sft_train.jsonl", [route_row("s1", "orig", "in_kb_with_drug", DRUG, "viem-loi-l1")])
    write(fl / "sft/sft_dev.jsonl", [])
    write(fl / "test/route_test.jsonl", [])
    write(tmp_path / "finetune/viem-loi/triplets_train.jsonl",
          [{"qid": "viem-loi-l1", "group": "viem-loi", "pos_ids": ["vinmec-a#001"], "pos": ["đoạn đúng"]}])
    (tmp_path / "chunk_data").mkdir()
    monkeypatch.setattr(Tool2, "fetch", lambda self, q, s: {"source": "label", "drug": "chlorhexidine", "passages": [
        {"id": "openfda-x#pregnancy", "src": "openfda", "text": "CHLORHEXIDINE — Pregnancy\nB"}]})
    [item] = tool2.export_items(tmp_path / "out", 5, set(), tmp_path)
    assert [(p["n"], p["tool"]) for p in item["passages"]] == [(1, "tool1"), (2, "tool2")]
    assert item["split"] == "train" and item["mixed"]
    view = kinds.teacher_view(item)
    assert set(view) == {"id", "query", "query_en", "passages"}
    assert view["passages"][1].startswith("[2] (Tool2) CHLORHEXIDINE")
