import json
import re
from collections.abc import Callable

from browseragent.actions import Action
from browseragent.browser import Element, HostAllowlist, Observation
from browseragent.llm import Completion


class FakeBrowser:
    """A tiny in-memory website: pages with clickable links and a text box."""

    def __init__(self, pages: dict[str, dict], start: str, allowed: list[str] | None = None):
        self.pages = pages
        self.url = start
        self.allowlist = HostAllowlist(allowed or ["site.test"])
        self.blocked: list[str] = []
        self.typed: dict[int, str] = {}
        self.actions: list[Action] = []

    def observe(self) -> Observation:
        page = self.pages[self.url]
        elements = [Element(id=i, tag=tag, text=text) for i, (tag, text, _) in enumerate(page["elements"], start=1)]
        return Observation(url=self.url, title=page["title"], elements=elements, text=page["text"])

    def act(self, action: Action) -> str:
        self.actions.append(action)
        page = self.pages[self.url]
        if action.action == "click":
            target = page["elements"][action.element_id - 1][2]
            if target == "covered":
                return f"error: {action.describe()} failed: another element is covering it"
            if target:
                self.url = target
        elif action.action == "type":
            self.typed[action.element_id] = action.text
        elif action.action == "goto":
            if not self.allowlist.allows(action.url):
                self.blocked.append(action.url)
                return "blocked: not an allowed site"
            self.url = action.url
        return f"ok: {action.describe()}"

    def screenshot(self, path) -> None:
        pass


PAGES = {
    "https://site.test/": {
        "title": "Home",
        "text": "Welcome. See our products.",
        "elements": [("a", "Products", "https://site.test/products"), ("a", "About", "https://site.test/about")],
    },
    "https://site.test/products": {
        "title": "Products",
        "text": "Blue mug costs $14.50. Red mug costs $12.00.",
        "elements": [("a", "Home", "https://site.test/")],
    },
    "https://site.test/about": {"title": "About", "text": "We make mugs.", "elements": []},
}


def action_json(action: str, element_id: int = -1, text: str = "", url: str = "", answer: str = "") -> str:
    return json.dumps(
        {"thought": "", "action": action, "element_id": element_id, "text": text, "url": url, "answer": answer}
    )


class ScriptedLLM:
    name = "scripted"

    def __init__(self, respond: Callable[[str], str] | list[str]):
        self.respond = respond
        self.prompts: list[str] = []

    def complete(self, prompt: str, *, system: str = "", schema: dict | None = None) -> Completion:
        self.prompts.append(prompt)
        text = self.respond(prompt) if callable(self.respond) else self.respond.pop(0)
        return Completion(text, input_tokens=100, output_tokens=20)


def element_id(prompt: str, text: str) -> int:
    match = re.search(rf"^\[(\d+)\] [^\n]*{re.escape(text)}", prompt, re.MULTILINE)
    if not match:
        raise AssertionError(f"no element containing {text!r} in prompt")
    return int(match.group(1))
