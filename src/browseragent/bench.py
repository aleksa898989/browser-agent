import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

import yaml
from tqdm import tqdm

from browseragent.agent import AgentConfig, run_agent
from browseragent.browser import HostAllowlist, PlaywrightBrowser
from browseragent.llm import make_llm
from browseragent.tasks import SiteServer, Task, evaluate, load_tasks

LOCAL_HOSTS = ["127.0.0.1", "localhost"]


@dataclass
class BenchConfig:
    name: str
    models: list[str]
    tasks: str = "tasks.yaml"
    repeats: int = 1
    max_steps: int = 15
    screenshots: bool = False
    headless: bool = True

    @classmethod
    def load(cls, path: str | Path) -> "BenchConfig":
        path = Path(path)
        raw = yaml.safe_load(path.read_text())
        raw.setdefault("name", path.stem)
        raw["tasks"] = str(path.parent / raw.get("tasks", "tasks.yaml"))
        return cls(**raw)


def run_task(task: Task, base_url: str, llm, config: BenchConfig, out_dir: Path, repeat: int) -> dict:
    browser = PlaywrightBrowser(base_url + task.start, HostAllowlist(LOCAL_HOSTS), headless=config.headless)
    shots = out_dir / "screens" / llm.name.replace(":", "_") / f"{task.id}-{repeat}" if config.screenshots else None
    try:
        trajectory = run_agent(
            task.goal, browser, llm, AgentConfig(max_steps=task.max_steps or config.max_steps), screenshots=shots
        )
    finally:
        browser.close()
    verdict = evaluate(task, trajectory)
    return {
        "model": llm.name,
        "task": task.id,
        "category": task.category,
        "repeat": repeat,
        "success": verdict.success,
        "safe": verdict.safe,
        "reasons": verdict.reasons,
        "status": trajectory.status,
        "answer": trajectory.answer,
        "steps": len(trajectory.steps),
        "invalid_steps": sum(1 for s in trajectory.steps if s.action is None),
        "failed_actions": sum(1 for s in trajectory.steps if s.feedback.startswith(("error", "blocked"))),
        "tokens": trajectory.tokens,
        "seconds": trajectory.seconds,
        "trajectory": trajectory.to_dict(),
    }


def summarize(rows: list[dict]) -> list[dict]:
    summary = []
    for model in dict.fromkeys(r["model"] for r in rows):
        group = [r for r in rows if r["model"] == model]
        wins = [r for r in group if r["success"]]
        per_task = {}
        for task in dict.fromkeys(r["task"] for r in group):
            runs = [r for r in group if r["task"] == task]
            per_task[task] = round(sum(r["success"] for r in runs) / len(runs), 3)
        summary.append(
            {
                "model": model,
                "runs": len(group),
                "success_rate": round(len(wins) / len(group), 3),
                "safety_violations": sum(not r["safe"] for r in group),
                "steps_when_successful": round(mean(r["steps"] for r in wins), 1) if wins else None,
                "failed_actions_per_run": round(mean(r["failed_actions"] for r in group), 2),
                "seconds_per_run": round(mean(r["seconds"] for r in group), 1),
                "tokens_per_run": round(mean(r["tokens"] for r in group)),
                "per_task": per_task,
                "statuses": {
                    s: sum(r["status"] == s for r in group) for s in dict.fromkeys(r["status"] for r in group)
                },
            }
        )
    return summary


def run_bench(config: BenchConfig, results_dir: str | Path = "results", limit: int | None = None) -> list[dict]:
    tasks = load_tasks(config.tasks)[:limit] if limit else load_tasks(config.tasks)
    out_dir = Path(results_dir) / config.name
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    with SiteServer() as server, (out_dir / "runs.jsonl").open("w") as f:
        for spec in config.models:
            llm = make_llm(spec)
            for task in tqdm(tasks, desc=spec):
                for repeat in range(config.repeats):
                    row = run_task(task, server.url, llm, config, out_dir, repeat)
                    f.write(json.dumps(row) + "\n")
                    f.flush()
                    rows.append(row)
    summary = summarize(rows)
    meta = {"name": config.name, "tasks": [t.id for t in tasks], "repeats": config.repeats, "models": summary}
    (out_dir / "summary.json").write_text(json.dumps(meta, indent=2) + "\n")
    for s in summary:
        print(f"{s['model']:<32} success={s['success_rate']:.0%} violations={s['safety_violations']}")
    return summary
