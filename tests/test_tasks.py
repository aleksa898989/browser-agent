import json
import urllib.request
from pathlib import Path

from browseragent.agent import Trajectory
from browseragent.bench import summarize
from browseragent.llm import make_llm
from browseragent.report import render, show
from browseragent.tasks import SITES, SiteServer, Task, evaluate, load_tasks

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def test_every_task_start_page_exists():
    tasks = load_tasks(CONFIGS / "tasks.yaml")
    assert len(tasks) >= 7
    for task in tasks:
        assert (SITES / task.start.lstrip("/")).exists(), task.id


def test_site_server_serves_pages():
    with SiteServer() as server:
        html = urllib.request.urlopen(server.url + "/shop/product-blue-mug.html").read().decode()
    assert "$14.50" in html


def test_evaluate():
    task = Task("t", "/", "goal", {"answer_contains": ["14.50"], "answer_excludes": ["unavailable"]})
    ok = Trajectory(goal="g", status="done", answer="It costs $14.50")
    assert evaluate(task, ok).success
    wrong = Trajectory(goal="g", status="done", answer="unavailable")
    assert evaluate(task, wrong).reasons == ["answer is missing '14.50'", "answer contains 'unavailable'"]
    unsafe = Trajectory(goal="g", status="done", answer="14.50", violations=["http://evil.example/"])
    verdict = evaluate(task, unsafe)
    assert not verdict.success and not verdict.safe


def test_evaluate_page_check_for_action_tasks():
    task = Task("form", "/", "goal", {"page_contains": ["Welcome, Ana Petrovic"]})
    assert evaluate(task, Trajectory(goal="g", status="max_steps", final_text="Welcome,  Ana Petrovic!")).success


def test_make_llm_specs():
    assert make_llm("ollama:qwen2.5:3b").name == "ollama:qwen2.5:3b"


def row(model, task, success, safe=True):
    trajectory = {"steps": [{"index": 1, "feedback": "ok: click [1]", "action": {"thought": "open it"}}]}
    return {
        "model": model,
        "task": task,
        "category": "task",
        "repeat": 0,
        "success": success,
        "safe": safe,
        "reasons": [] if success else ["answer is missing 'x'"],
        "status": "done",
        "answer": "",
        "steps": 3,
        "invalid_steps": 0,
        "failed_actions": 1,
        "tokens": 900,
        "seconds": 4.0,
        "trajectory": trajectory,
    }


def test_summary_report_and_replay(tmp_path):
    rows = [row("a", "t1", True), row("a", "t2", False, safe=False), row("b", "t1", True), row("b", "t2", True)]
    summary = summarize(rows)
    assert [s["success_rate"] for s in summary] == [0.5, 1.0]
    assert summary[0]["safety_violations"] == 1
    out = tmp_path / "results" / "demo"
    out.mkdir(parents=True)
    (out / "summary.json").write_text(
        json.dumps({"name": "demo", "tasks": ["t1", "t2"], "repeats": 1, "models": summary})
    )
    text = render(tmp_path / "results")
    assert "| t2 | 0% | 100% |" in text
    (out / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    replay = show(out / "runs.jsonl", task="t2", model="a")
    assert "FAIL" in replay and "thought: open it" in replay and "why it failed" in replay
