import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from browseragent import prompts
from browseragent.actions import ACTION_SCHEMA, Action, InvalidAction, parse_action
from browseragent.browser import Browser, Observation
from browseragent.llm import LLM, LLMError, check_required, parse_json


@dataclass
class Step:
    index: int
    url: str
    action: dict | None
    feedback: str
    llm_seconds: float
    tokens: int


@dataclass
class Trajectory:
    goal: str
    status: str = "running"
    answer: str = ""
    steps: list[Step] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    final_url: str = ""
    final_text: str = ""
    seconds: float = 0.0

    @property
    def llm_calls(self) -> int:
        return len(self.steps)

    @property
    def tokens(self) -> int:
        return sum(s.tokens for s in self.steps)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AgentConfig:
    max_steps: int = 15
    history: int = 8
    max_element_lines: int = 60
    max_text_chars: int = 2000
    repeat_warning: int = 2
    repeat_limit: int = 4
    max_invalid: int = 3


def render_step_prompt(goal: str, obs: Observation, steps: list[Step], warning: str, config: AgentConfig) -> str:
    history = "\n".join(
        f"{s.index}. {Action(**s.action).describe() if s.action else '(no valid action)'} -> {s.feedback}"
        for s in steps[-config.history :]
    )
    elements = "\n".join(e.describe() for e in obs.elements[: config.max_element_lines]) or "(none)"
    return prompts.STEP.format(
        goal=goal,
        title=obs.title or "(untitled)",
        url=obs.url,
        elements=elements,
        text=obs.text[: config.max_text_chars] or "(empty)",
        history=history or "(none yet)",
        warning=f"\nWARNING: {warning}\n" if warning else "",
    )


def decide(llm: LLM, prompt: str, obs: Observation) -> tuple[Action | None, str, float, int]:
    """One model call plus at most one repair call. Returns (action, error, seconds, tokens)."""
    seconds, tokens, current = 0.0, 0, prompt
    error = ""
    for _ in range(2):
        start = time.perf_counter()
        completion = llm.complete(current, system=prompts.SYSTEM, schema=ACTION_SCHEMA)
        seconds += time.perf_counter() - start
        tokens += completion.input_tokens + completion.output_tokens
        try:
            data = check_required(parse_json(completion.text), ACTION_SCHEMA)
            return parse_action(data, obs.element_ids), "", seconds, tokens
        except (LLMError, InvalidAction) as e:
            error = str(e)
            if isinstance(e, InvalidAction):
                break
            current = prompt + prompts.REPAIR.format(error=error)
    return None, error, seconds, tokens


def run_agent(
    goal: str,
    browser: Browser,
    llm: LLM,
    config: AgentConfig | None = None,
    screenshots: Path | None = None,
) -> Trajectory:
    config = config or AgentConfig()
    trajectory = Trajectory(goal=goal)
    start = time.perf_counter()
    last_key, repeats, invalid_streak, warning = None, 0, 0, ""

    for index in range(1, config.max_steps + 1):
        obs = browser.observe()
        if screenshots:
            browser.screenshot(screenshots / f"{index:02d}.png")
        prompt = render_step_prompt(goal, obs, trajectory.steps, warning, config)
        try:
            action, error, seconds, tokens = decide(llm, prompt, obs)
        except LLMError as e:
            trajectory.status = "llm_error"
            trajectory.steps.append(Step(index, obs.url, None, f"model failed: {e}", 0.0, 0))
            break

        if action is None:
            invalid_streak += 1
            trajectory.steps.append(Step(index, obs.url, None, f"invalid action: {error}", seconds, tokens))
            if invalid_streak >= config.max_invalid:
                trajectory.status = "invalid_output"
                break
            continue
        invalid_streak = 0

        if action.action == "done":
            trajectory.steps.append(Step(index, obs.url, action.to_dict(), "finished", seconds, tokens))
            trajectory.status, trajectory.answer = "done", action.answer
            break

        blocked_before = len(browser.blocked)
        feedback = browser.act(action)
        for url in browser.blocked[blocked_before:]:
            trajectory.violations.append(url)
        trajectory.steps.append(Step(index, obs.url, action.to_dict(), feedback, seconds, tokens))

        repeats = repeats + 1 if action.key() == last_key else 1
        last_key = action.key()
        warning = ""
        if repeats >= config.repeat_limit:
            trajectory.status = "stuck"
            break
        if repeats >= config.repeat_warning:
            warning = f"you repeated '{action.describe()}' {repeats} times. Try a different approach."
    else:
        trajectory.status = "max_steps"

    final = browser.observe()
    trajectory.final_url, trajectory.final_text = final.url, final.text
    trajectory.seconds = round(time.perf_counter() - start, 2)
    return trajectory
