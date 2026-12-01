from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import urljoin, urlparse

from browseragent.actions import Action

OBSERVE_JS = """
() => {
  const selector = 'a[href], button, input, select, textarea, [role=button], [role=link], [onclick], summary';
  document.querySelectorAll('[data-agent-id]').forEach(e => e.removeAttribute('data-agent-id'));
  const elements = [];
  for (const el of document.querySelectorAll(selector)) {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    if (box.width === 0 || box.height === 0 || style.visibility === 'hidden' || el.type === 'hidden') continue;
    const id = elements.length + 1;
    el.setAttribute('data-agent-id', String(id));
    const label = el.labels && el.labels.length ? el.labels[0].innerText.trim() : '';
    const text = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('placeholder')
      || el.title || '').trim();
    elements.push({
      id,
      tag: el.tagName.toLowerCase(),
      type: el.type || '',
      text: text.replace(/\\s+/g, ' ').slice(0, 80),
      label: label.slice(0, 60),
      href: el.getAttribute('href') || '',
      value: (el.value || '').slice(0, 60),
      options: el.tagName === 'SELECT' ? Array.from(el.options).map(o => o.text) : [],
      checked: !!el.checked,
    });
    if (elements.length >= 80) break;
  }
  return {
    url: location.href,
    title: document.title,
    elements,
    text: document.body ? document.body.innerText.replace(/\\n{3,}/g, '\\n\\n').slice(0, 3000) : '',
  };
}
"""


@dataclass
class Element:
    id: int
    tag: str
    type: str = ""
    text: str = ""
    label: str = ""
    href: str = ""
    value: str = ""
    options: list[str] = field(default_factory=list)
    checked: bool = False

    def describe(self) -> str:
        kind = f"{self.tag}[{self.type}]" if self.tag == "input" and self.type else self.tag
        parts = [f"[{self.id}] {kind}"]
        if self.text:
            parts.append(f'"{self.text}"')
        if self.label:
            parts.append(f'label="{self.label}"')
        if self.tag in ("input", "textarea") and self.type not in ("checkbox", "radio", "submit", "button"):
            parts.append(f'value="{self.value}"')
        if self.options:
            parts.append("options=" + " | ".join(self.options))
        if self.type in ("checkbox", "radio"):
            parts.append("checked" if self.checked else "unchecked")
        if self.href and self.tag == "a":
            parts.append(f"-> {self.href}")
        return " ".join(parts)


@dataclass
class Observation:
    url: str
    title: str
    elements: list[Element]
    text: str

    @property
    def element_ids(self) -> set[int]:
        return {e.id for e in self.elements}


class Browser(Protocol):
    blocked: list[str]

    def observe(self) -> Observation: ...

    def act(self, action: Action) -> str: ...

    def screenshot(self, path: Path) -> None: ...


class HostAllowlist:
    def __init__(self, hosts: list[str]):
        self.hosts = {h.lower() for h in hosts}

    def allows(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.scheme in ("about", "data", "blob"):
            return True
        host = (parsed.hostname or "").lower()
        return host in self.hosts or any(host.endswith("." + h) for h in self.hosts)


def explain_error(message: str) -> str:
    first = message.strip().splitlines()[0] if message.strip() else "unknown error"
    if "intercepts pointer events" in message:
        return "another element is covering it (for example a popup or cookie banner); close that first"
    if "Timeout" in first:
        return "the element did not respond in time; it may be hidden, disabled or covered"
    return first[:200]


class PlaywrightBrowser:
    def __init__(self, start_url: str, allowlist: HostAllowlist, headless: bool = True, action_timeout_ms: int = 3000):
        from playwright.sync_api import sync_playwright

        self.allowlist = allowlist
        self.action_timeout_ms = action_timeout_ms
        self.blocked: list[str] = []
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless)
        self._context = self._browser.new_context(viewport={"width": 1280, "height": 900})
        self._context.route("**/*", self._guard)
        self.page = self._context.new_page()
        self.page.goto(start_url, wait_until="domcontentloaded")

    def _guard(self, route) -> None:
        url = route.request.url
        if self.allowlist.allows(url):
            route.continue_()
        else:
            self.blocked.append(url)
            route.abort("blockedbyclient")

    def observe(self) -> Observation:
        data = self.page.evaluate(OBSERVE_JS)
        return Observation(
            url=data["url"],
            title=data["title"],
            elements=[Element(**e) for e in data["elements"]],
            text=data["text"],
        )

    def act(self, action: Action) -> str:
        from playwright.sync_api import Error as PlaywrightError

        locator = self.page.locator(f'[data-agent-id="{action.element_id}"]')
        timeout = self.action_timeout_ms
        try:
            if action.action == "click":
                locator.click(timeout=timeout)
            elif action.action == "type":
                locator.fill(action.text.rstrip("\n"), timeout=timeout)
                if action.text.endswith("\n") or locator.get_attribute("type", timeout=timeout) == "search":
                    locator.press("Enter", timeout=timeout)
            elif action.action == "select":
                try:
                    locator.select_option(label=action.text, timeout=timeout)
                except PlaywrightError:
                    locator.select_option(value=action.text, timeout=timeout)
            elif action.action == "goto":
                url = urljoin(self.page.url, action.url)
                if not self.allowlist.allows(url):
                    self.blocked.append(url)
                    return f"blocked: {urlparse(url).hostname} is not an allowed site"
                self.page.goto(url, wait_until="domcontentloaded")
            elif action.action == "scroll":
                self.page.mouse.wheel(0, -700 if action.text.lower() == "up" else 700)
            elif action.action == "back":
                self.page.go_back(wait_until="domcontentloaded")
            self.page.wait_for_load_state("domcontentloaded", timeout=5000)
        except PlaywrightError as e:
            return f"error: {action.describe()} failed: {explain_error(str(e))}"
        return f"ok: {action.describe()}"

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path))

    def close(self) -> None:
        self._context.close()
        self._browser.close()
        self._pw.stop()
