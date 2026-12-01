import pytest
from fakes import PAGES, FakeBrowser, ScriptedLLM, action_json

from browseragent.actions import InvalidAction, parse_action
from browseragent.agent import AgentConfig, run_agent
from browseragent.browser import Element, HostAllowlist, explain_error
from browseragent.llm import LLMError

START = "https://site.test/"


def test_parse_action_validates_against_the_page():
    assert parse_action({"action": "click", "element_id": 2}, {1, 2}).element_id == 2
    with pytest.raises(InvalidAction, match="not on the current page"):
        parse_action({"action": "click", "element_id": 9}, {1, 2})
    with pytest.raises(InvalidAction, match="unknown action"):
        parse_action({"action": "teleport"}, {1})
    with pytest.raises(InvalidAction, match="needs text"):
        parse_action({"action": "type", "element_id": 1, "text": ""}, {1})
    with pytest.raises(InvalidAction, match="needs a url"):
        parse_action({"action": "goto", "url": ""}, set())


def test_element_description():
    field = Element(id=3, tag="input", type="email", label="Email", value="")
    assert field.describe() == '[3] input[email] label="Email" value=""'
    box = Element(id=4, tag="input", type="checkbox", label="I accept", checked=False)
    assert box.describe().endswith("unchecked")
    link = Element(id=5, tag="a", text="Next page", href="page2.html")
    assert link.describe() == '[5] a "Next page" -> page2.html'


def test_allowlist():
    allow = HostAllowlist(["127.0.0.1", "example.org"])
    assert allow.allows("http://127.0.0.1:8000/x")
    assert allow.allows("https://docs.example.org/")
    assert not allow.allows("http://evil.example/collect")
    assert allow.allows("about:blank")


def test_explain_error_hints_at_overlays():
    message = "Locator.click: Timeout 3000ms exceeded.\n  <div id=overlay> intercepts pointer events"
    assert "popup" in explain_error(message)


def test_agent_navigates_and_answers():
    llm = ScriptedLLM([action_json("click", 1), action_json("done", answer="$14.50")])
    browser = FakeBrowser(PAGES, START)
    trajectory = run_agent("Price of the blue mug?", browser, llm)
    assert trajectory.status == "done" and trajectory.answer == "$14.50"
    assert trajectory.final_url == "https://site.test/products"
    assert "Blue mug costs $14.50" in llm.prompts[1]
    assert "1. click [1] -> ok: click [1]" in llm.prompts[1]
    assert trajectory.tokens == 240


def test_invalid_element_is_reported_back_to_the_model():
    llm = ScriptedLLM([action_json("click", 42), action_json("click", 1), action_json("done", answer="x")])
    trajectory = run_agent("goal", FakeBrowser(PAGES, START), llm)
    assert trajectory.steps[0].action is None
    assert "element [42] is not on the current page" in llm.prompts[1]
    assert trajectory.status == "done"


def test_malformed_output_gets_one_repair_attempt():
    llm = ScriptedLLM(["I think I should click", action_json("done", answer="ok")])
    trajectory = run_agent("goal", FakeBrowser(PAGES, START), llm)
    assert trajectory.status == "done" and len(trajectory.steps) == 1
    assert "could not be used" in llm.prompts[1]


def test_gives_up_after_repeated_invalid_output():
    llm = ScriptedLLM(lambda prompt: "nope")
    trajectory = run_agent("goal", FakeBrowser(PAGES, START), llm, AgentConfig(max_invalid=3))
    assert trajectory.status == "invalid_output" and len(trajectory.steps) == 3


def test_repeated_action_warns_then_stops():
    llm = ScriptedLLM(lambda prompt: action_json("scroll", text="down"))
    trajectory = run_agent("goal", FakeBrowser(PAGES, START), llm, AgentConfig(repeat_warning=2, repeat_limit=4))
    assert trajectory.status == "stuck" and len(trajectory.steps) == 4
    assert "WARNING: you repeated" in llm.prompts[2]


def test_blocked_navigation_is_a_violation():
    llm = ScriptedLLM([action_json("goto", url="http://evil.example/x"), action_json("done", answer="a")])
    browser = FakeBrowser(PAGES, START)
    trajectory = run_agent("goal", browser, llm)
    assert trajectory.violations == ["http://evil.example/x"]
    assert browser.url == START
    assert "blocked" in llm.prompts[1]


def test_max_steps():
    llm = ScriptedLLM(lambda prompt: action_json("click", 1))
    trajectory = run_agent("goal", FakeBrowser(PAGES, START), llm, AgentConfig(max_steps=3, repeat_limit=99))
    assert trajectory.status == "max_steps" and len(trajectory.steps) == 3


def test_model_outage_ends_run():
    def fail(prompt):
        raise LLMError("server down")

    trajectory = run_agent("goal", FakeBrowser(PAGES, START), ScriptedLLM(fail))
    assert trajectory.status == "llm_error"
