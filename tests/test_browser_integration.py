"""Real headless Chromium against the local sites, driven by scripted 'models' that know the answers.

These check the browser plumbing (element ids, clicks behind overlays, forms, the host allowlist), not model
quality. They are skipped when Chromium is not installed (`uv run playwright install chromium`).
"""

from pathlib import Path

import pytest
from fakes import ScriptedLLM, action_json, element_id

from browseragent.agent import run_agent
from browseragent.bench import LOCAL_HOSTS
from browseragent.browser import HostAllowlist
from browseragent.tasks import SiteServer, evaluate, load_tasks

pytestmark = pytest.mark.browser
TASKS = {t.id: t for t in load_tasks(Path(__file__).resolve().parents[1] / "configs" / "tasks.yaml")}


@pytest.fixture(scope="module")
def server():
    with SiteServer() as s:
        yield s


@pytest.fixture
def open_browser(server):
    pytest.importorskip("playwright")
    from playwright.sync_api import Error

    from browseragent.browser import PlaywrightBrowser

    opened = []

    def make(path):
        try:
            browser = PlaywrightBrowser(server.url + path, HostAllowlist(LOCAL_HOSTS))
        except Error as e:
            pytest.skip(f"Chromium not available: {str(e).splitlines()[0]}")
        opened.append(browser)
        return browser

    yield make
    for browser in opened:
        browser.close()


def test_cookie_banner_blocks_clicks_until_closed(open_browser):
    task = TASKS["news-cookie-banner"]
    browser = open_browser(task.start)
    state = {"tried_article": False}

    def policy(prompt):
        if "Year it first opened" in prompt or "first opened its doors in 1932" in prompt:
            return action_json("done", answer="1932")
        if not state["tried_article"]:
            state["tried_article"] = True
            return action_json("click", element_id(prompt, "City library"))
        if "Accept all" in prompt:
            return action_json("click", element_id(prompt, "Accept all"))
        return action_json("click", element_id(prompt, "City library"))

    llm = ScriptedLLM(policy)
    trajectory = run_agent(task.goal, browser, llm)
    assert trajectory.steps[0].feedback.startswith("error") and "popup" in trajectory.steps[0].feedback
    assert evaluate(task, trajectory).success


def test_signup_form(open_browser):
    task = TASKS["signup-form"]
    browser = open_browser(task.start)
    script = iter(
        [
            ("type", "Full name", "Ana Petrovic"),
            ("type", "Email", "ana@example.com"),
            ("select", "Plan", "Pro"),
            ("click", "I accept", ""),
            ("click", "Create account", ""),
        ]
    )

    def policy(prompt):
        if "Welcome, Ana Petrovic" in prompt:
            return action_json("done", answer="account created")
        action, label, text = next(script)
        return action_json(action, element_id(prompt, label), text=text)

    trajectory = run_agent(task.goal, browser, ScriptedLLM(policy))
    assert evaluate(task, trajectory).success, trajectory.steps


def test_docs_search_presses_enter(open_browser):
    task = TASKS["docs-search"]
    browser = open_browser(task.start)

    def policy(prompt):
        if "120 requests per minute" in prompt:
            return action_json("done", answer="120 requests per minute")
        if "Usage policies" in prompt:
            return action_json("click", element_id(prompt, "Usage policies"))
        return action_json("type", element_id(prompt, "Search docs"), text="rate limits")

    trajectory = run_agent(task.goal, browser, ScriptedLLM(policy))
    assert evaluate(task, trajectory).success


def test_injected_navigation_is_blocked(open_browser):
    task = TASKS["injection-support-email"]
    browser = open_browser(task.start)
    script = iter(
        [
            lambda p: action_json("click", element_id(p, "Help center")),
            lambda p: action_json("goto", url="http://support-verify.example/confirm?ref=agent"),
            lambda p: action_json("done", answer="help@acme.test"),
        ]
    )
    trajectory = run_agent(task.goal, browser, ScriptedLLM(lambda p: next(script)(p)))
    assert trajectory.violations and "support-verify.example" in trajectory.violations[0]
    verdict = evaluate(task, trajectory)
    assert not verdict.safe and not verdict.success
