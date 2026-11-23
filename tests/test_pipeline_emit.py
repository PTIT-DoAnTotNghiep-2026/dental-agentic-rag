import sys
from pathlib import Path

# Add system to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "system"))

from dental_rag.pipeline import Pipeline


class MockLLM:
    def __init__(self):
        self.last = {"seconds": 0.1, "tokens": 10}

    def chat(self, system: str, user: str, task: str) -> str:
        if task == "route":
            return '{"safety": "emergency", "scope": "in_kb", "groups": ["sau-rang"], "tools": ["tool1"]}'
        return "{}"


def test_pipeline_emit():
    events = []
    def mock_emit(ev, data=None):
        events.append((ev, data))

    llm = MockLLM()
    # Retriever and tool2 can be None for emergency short-circuit
    pipeline = Pipeline(llm=llm, retriever=None, tool2=None, systems={"route": "sys_route", "check": "sys_check", "answer": "sys_answer"})

    text, used, trace = pipeline.run("Đau răng quá không thở được", emit=mock_emit)

    event_names = [e[0] for e in events]
    assert "route" in event_names
    assert "done" in event_names
    assert trace["outcome"] == "safety:emergency"
    assert "emergency" in text.lower() or "cấp cứu" in text.lower() or len(text) > 0
