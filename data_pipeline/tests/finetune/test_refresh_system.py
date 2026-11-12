"""refresh-system: ghi lại system prompt của các tập đã tách."""
import json
from types import SimpleNamespace

from dental_data.finetune.orchestrator import __main__ as cli
from dental_data.finetune.orchestrator.sft import system_prompts


def sample(task: str, system: str, n: int) -> dict:
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": f"câu hỏi {n}"},
                         {"role": "assistant", "content": f"đáp án {n}"}], "meta": {"task": task, "id": f"{task}-{n}"}}


def test_refresh_system_replaces_only_system_prompt(tmp_path):
    systems = system_prompts()
    rows = [sample("check", "prompt cũ", 0), sample("route", systems["route"], 1), sample("answer", "prompt cũ", 2)]
    for rel in ("sft/sft_train.jsonl", "test/check_test.jsonl"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    cli.refresh_system(cli.Paths(str(tmp_path / "out")), SimpleNamespace(final_dir=str(tmp_path)))

    for rel in ("sft/sft_train.jsonl", "test/check_test.jsonl"):
        got = [json.loads(line) for line in (tmp_path / rel).read_text(encoding="utf-8").splitlines()]
        assert [g["messages"][0]["content"] for g in got] == [systems["check"], systems["route"], systems["answer"]]
        assert [g["messages"][1:] for g in got] == [r["messages"][1:] for r in rows]
        assert [g["meta"] for g in got] == [r["meta"] for r in rows]
