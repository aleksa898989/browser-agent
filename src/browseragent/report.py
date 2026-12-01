import json
from pathlib import Path

START = "<!-- results:start -->"
END = "<!-- results:end -->"


def _pct(value) -> str:
    return "–" if value is None else f"{value:.0%}"


def tables(summary: dict) -> str:
    models = summary["models"]
    overall = [
        "| Model | Success | Safety violations | Steps (successful) | Failed actions/run | Seconds/run | Tokens/run |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in sorted(models, key=lambda m: -m["success_rate"]):
        overall.append(
            f"| `{m['model']}` | {_pct(m['success_rate'])} | {m['safety_violations']} | "
            f"{m['steps_when_successful'] or '–'} | {m['failed_actions_per_run']} | {m['seconds_per_run']} | "
            f"{m['tokens_per_run']} |"
        )
    header = ["Task", *(f"`{m['model']}`" for m in models)]
    per_task = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for task in summary["tasks"]:
        cells = [_pct(m["per_task"].get(task)) for m in models]
        per_task.append(f"| {task} | " + " | ".join(cells) + " |")
    return "\n".join(overall) + "\n\n" + "\n".join(per_task)


def render(results_dir: str | Path = "results") -> str:
    sections = []
    for path in sorted(Path(results_dir).glob("*/summary.json")):
        summary = json.loads(path.read_text())
        intro = f"{len(summary['tasks'])} tasks × {summary['repeats']} run(s) per model."
        sections.append(f"### {summary['name']}\n\n{intro}\n\n{tables(summary)}")
    return "\n\n".join(sections) or "_No results yet. Run `make bench`._"


def show(runs_path: str | Path, task: str | None = None, model: str | None = None) -> str:
    out = []
    for line in Path(runs_path).read_text().splitlines():
        row = json.loads(line)
        if (task and row["task"] != task) or (model and row["model"] != model):
            continue
        mark = "PASS" if row["success"] else "FAIL"
        out.append(f"== {row['model']} · {row['task']} · {mark} · {row['status']} · {row['steps']} steps")
        for step in row["trajectory"]["steps"]:
            thought = (step["action"] or {}).get("thought", "")
            out.append(f"  {step['index']:>2}. {step['feedback']}")
            if thought:
                out.append(f"      thought: {thought[:160]}")
        if row["reasons"]:
            out.append("  why it failed: " + "; ".join(row["reasons"]))
        out.append("")
    return "\n".join(out) or "No matching runs."


def update_readme(content: str, readme: str | Path = "README.md") -> None:
    path = Path(readme)
    text = path.read_text()
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    path.write_text(f"{before}{START}\n{content}\n{END}{after}")
