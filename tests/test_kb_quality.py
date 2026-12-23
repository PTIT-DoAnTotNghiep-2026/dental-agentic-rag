"""Kiểm thử Lớp 3: Phân tầng nguồn (Tier 1–4) & Bộ lọc mẹo dân gian chưa kiểm chứng (kb_quality.py)."""

import numpy as np
import pytest

from dental_rag.kb_quality import (
    SOURCE_TIERS,
    filter_passages_quality,
    is_unverified_diy_remedy,
    source_priority_weight,
    source_tier,
)
from dental_rag.retriever import Retriever, build_langs


def test_all_12_corpus_sources_assigned_expected_tiers():
    # Tier 4: Hướng dẫn chuẩn / Bộ Y tế / nguồn chính thống quốc tế
    for src in ("qd3108", "msd", "nidcr", "medlineplus"):
        assert source_tier(src) == 4
    # Tier 3: Tạp chí khoa học / bài báo học thuật
    for src in ("europepmc", "tapchiyhoctphcm"):
        assert source_tier(src) == 3
    # Tier 2: Bệnh viện chuyên khoa Răng Hàm Mặt
    for src in ("rhm-trunguong", "rhm-tphcm", "benhvienranghammatdn"):
        assert source_tier(src) == 2
    # Tier 1: Cổng thông tin sức khỏe phổ thông (áp dụng lọc mẹo DIY)
    for src in ("vinmec", "tamanh", "suckhoedoisong"):
        assert source_tier(src) == 1
    assert len({k for k in SOURCE_TIERS if k in {
        "qd3108", "msd", "nidcr", "medlineplus", "europepmc", "tapchiyhoctphcm",
        "rhm-trunguong", "rhm-tphcm", "benhvienranghammatdn", "vinmec", "tamanh", "suckhoedoisong",
    }}) == 12
    assert source_priority_weight("qd3108") > source_priority_weight("rhm-trunguong") > source_priority_weight("suckhoedoisong")


@pytest.mark.parametrize("src,text", [
    ("tamanh", "Có thể dùng thêm giấm táo pha loãng để súc miệng trị hôi miệng tại nhà mỗi sáng."),
    ("suckhoedoisong", "Tự pha nước súc miệng tinh dầu bạc hà hoặc tinh dầu tràm trà tại nhà giúp giảm ê buốt răng."),
    ("vinmec", "Pha loãng oxy già với nước để súc miệng tại nhà giúp làm trắng răng và giảm đau."),
    ("suckhoedoisong", "Đắp tỏi giã nát hoặc lá trầu không trực tiếp lên chỗ răng đau để giảm nhức."),
    ("tamanh", "Súc miệng bằng hỗn hợp baking soda và nước cốt chanh giúp loại bỏ mảng bám."),
])
def test_blocks_unverified_diy_remedies_in_tier_1_sources(src, text):
    assert is_unverified_diy_remedy(text, src) is True


@pytest.mark.parametrize("src,text", [
    # Tier 3–4 (và Tier 2 chuyên khoa): giữ nguyên để không mất nội dung phân tích chuyên môn về mẹo dân gian
    ("tapchiyhoctphcm", "Nghiên cứu đánh giá tác dụng của tinh dầu tự nhiên và giấm táo đối với độ mòn men răng."),
    ("europepmc", "Essential oil mouthrinse and diluted hydrogen peroxide were evaluated in clinical trials."),
    ("qd3108", "Bệnh nhân tự đắp tỏi hoặc súc miệng oxy già tự pha có nguy cơ bỏng niêm mạc miệng."),
    ("msd", "Không khuyến cáo dùng giấm táo hay oxy già tự pha do nguy cơ kích ứng mô mềm."),
    ("rhm-trunguong", "Tác hại của việc đắp tỏi và súc miệng tinh dầu tự pha lên nướu đang viêm."),
    # Ngay ở Tier 1: đoạn y khoa bình thường hoặc đoạn CẢNH BÁO không nên dùng mẹo dân gian vẫn được giữ lại
    ("vinmec", "Chải răng 2 lần mỗi ngày bằng kem đánh răng chứa fluoride 1450 ppm giúp ngừa sâu răng."),
    ("tamanh", "Không nên súc miệng bằng giấm táo vì axit có thể gây mòn men răng nghiêm trọng."),
    ("suckhoedoisong", "Tránh tự pha oxy già súc miệng tại nhà vì dễ gây bỏng niêm mạc miệng."),
])
def test_preserves_tier_2_to_4_and_safe_or_warning_tier_1_passages(src, text):
    assert is_unverified_diy_remedy(text, src) is False


def test_filter_passages_quality_and_retriever_integration():
    class _FakeAssets:
        groups = ["hoi-mieng"]
        def embed_path(self, m):
            from pathlib import Path
            return Path(".")

    class _DummyEmb:
        def __init__(self, p, d): pass
        def embed(self, texts):
            return np.array([[1.0, 0.0, 0.0, 0.0] for _ in texts], dtype=np.float32)

    docs = [
        {"id": "tamanh-diy#001", "doc_id": "d1", "title": "Cách trị hôi miệng tại nhà", "lang": "vi",
         "source": "tamanh", "url": None,
         "text": "Cách trị hôi miệng tại nhà: dùng giấm táo pha loãng súc miệng mỗi ngày giúp giảm hôi miệng."},
        {"id": "suckhoedoisong-diy#002", "doc_id": "d2", "title": "Mẹo giảm hôi miệng", "lang": "vi",
         "source": "suckhoedoisong", "url": None,
         "text": "Tự pha nước súc miệng tinh dầu bạc hà giúp thơm miệng và giảm hôi miệng."},
        {"id": "qd3108-ok#003", "doc_id": "d3", "title": "Hôi miệng", "lang": "vi",
         "source": "qd3108", "url": None,
         "text": "Điều trị hôi miệng gồm vệ sinh răng miệng, cạo lưỡi và xử lý nguyên nhân nha chu."},
    ]
    kept, dropped = filter_passages_quality(docs)
    assert [d["id"] for d in kept] == ["qd3108-ok#003"]
    assert len(dropped) == 2

    mat = np.array([[1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], dtype=np.float32)
    ret_v2 = Retriever(_FakeAssets(), device="cpu", top_k=3, use_ft=False, embedder=_DummyEmb, use_v2_scoring=True)
    ret_v2._groups["hoi-mieng"] = {"docs": {d["id"]: d for d in docs}, "langs": build_langs(docs, mat), "model": "bge-m3"}
    hits_v2 = ret_v2.search(["hoi-mieng"], "trị hôi miệng tại nhà", "halitosis treatment", k=3)
    assert [h["id"] for h in hits_v2] == ["qd3108-ok#003"]

    # Tắt v2 scoring -> giữ nguyên hành vi v1 (không lọc)
    ret_v1 = Retriever(_FakeAssets(), device="cpu", top_k=3, use_ft=False, embedder=_DummyEmb, use_v2_scoring=False)
    ret_v1._groups["hoi-mieng"] = {"docs": {d["id"]: d for d in docs}, "langs": build_langs(docs, mat), "model": "bge-m3"}
    hits_v1 = ret_v1.search(["hoi-mieng"], "trị hôi miệng tại nhà", "halitosis treatment", k=3)
    assert len(hits_v1) == 3
