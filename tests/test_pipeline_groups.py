# dental_rag được cài vào môi trường: pip install -e system
"""Tool 1 tìm trong nhóm nào khi ROUTE không chọn nhóm, hoặc chọn nhóm chưa nạp (quy tắc của commit 529a57c)."""

from dental_rag.pipeline import Pipeline

ALL = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]


class FakeRetriever:
    def __init__(self, groups):
        self.groups = list(groups)
        self.last_load_s = 0.0
        self.searched = []

    def search(self, groups, query_vi, query_en, k=None):
        self.searched.append(list(groups))
        return []


def searched_groups(loaded, route_groups):
    retriever = FakeRetriever(loaded)
    pipeline = Pipeline(llm=None, retriever=retriever, tool2=None, systems={})
    trace = {"timing": {}, "rounds": [], "errors": [], "groups_not_loaded": []}
    pipeline.gather(["tool1"], route_groups, "câu hỏi", "question", "in_kb", trace, 1)
    return retriever.searched[0], trace["groups_not_loaded"]


def test_route_group_is_used():
    assert searched_groups(ALL, ["viem-loi"]) == (["viem-loi"], [])


def test_no_route_group_searches_every_loaded_group():
    assert searched_groups(ALL, []) == (ALL, [])


def test_group_not_loaded_searches_every_loaded_group():
    assert searched_groups(ALL, ["khong-co"]) == (ALL, [["khong-co"]])


def test_single_loaded_group():
    assert searched_groups(["hoi-mieng"], []) == (["hoi-mieng"], [])
    assert searched_groups(["hoi-mieng"], ["sau-rang"]) == (["hoi-mieng"], [["sau-rang"]])
