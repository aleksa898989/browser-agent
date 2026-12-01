import argparse
import time
from pathlib import Path
from urllib.parse import urlparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="browser-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Give the agent a goal and a start page")
    run.add_argument("goal")
    run.add_argument("--start-url", required=True)
    run.add_argument("--llm", default="ollama:qwen2.5:7b", help="provider:model, e.g. anthropic:claude-opus-5-5")
    run.add_argument("--allow", nargs="*", default=None, help="Allowed hosts (default: the start URL's host)")
    run.add_argument("--max-steps", type=int, default=15)
    run.add_argument("--headed", action="store_true", help="Show the browser window")
    run.add_argument("--screenshots", type=Path, help="Save a screenshot per step into this folder")

    bench = sub.add_parser("bench", help="Run the task benchmark on the local sites")
    bench.add_argument("config")
    bench.add_argument("--limit", type=int)

    report = sub.add_parser("report", help="Print results tables")
    report.add_argument("--update-readme", action="store_true")

    show = sub.add_parser("show", help="Replay recorded trajectories step by step")
    show.add_argument("runs", type=Path, help="results/<name>/runs.jsonl")
    show.add_argument("--task")
    show.add_argument("--model")

    serve = sub.add_parser("serve", help="Serve the benchmark sites to look at them in a browser")
    serve.add_argument("--port", type=int, default=8765)

    args = parser.parse_args()

    if args.command == "run":
        from browseragent.agent import AgentConfig, run_agent
        from browseragent.browser import HostAllowlist, PlaywrightBrowser
        from browseragent.llm import make_llm

        hosts = args.allow if args.allow is not None else [urlparse(args.start_url).hostname]
        browser = PlaywrightBrowser(args.start_url, HostAllowlist(hosts), headless=not args.headed)
        try:
            trajectory = run_agent(
                args.goal, browser, make_llm(args.llm), AgentConfig(max_steps=args.max_steps), args.screenshots
            )
        finally:
            browser.close()
        for step in trajectory.steps:
            print(f"{step.index:>2}. {step.feedback}")
        print(f"\nstatus: {trajectory.status}\nanswer: {trajectory.answer}")
        if trajectory.violations:
            print(f"blocked navigation attempts: {', '.join(trajectory.violations)}")
    elif args.command == "bench":
        from browseragent.bench import BenchConfig, run_bench

        run_bench(BenchConfig.load(args.config), limit=args.limit)
    elif args.command == "report":
        from browseragent.report import render, update_readme

        content = render()
        print(content)
        if args.update_readme:
            update_readme(content)
    elif args.command == "show":
        from browseragent.report import show as show_runs

        print(show_runs(args.runs, task=args.task, model=args.model))
    elif args.command == "serve":
        from browseragent.tasks import SiteServer

        with SiteServer(port=args.port) as server:
            print(f"Serving benchmark sites at {server.url} (Ctrl-C to stop)")
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
