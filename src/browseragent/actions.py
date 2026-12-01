from dataclasses import asdict, dataclass

ACTIONS = ("click", "type", "select", "goto", "scroll", "back", "done")

ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "thought": {"type": "string"},
        "action": {"type": "string", "enum": list(ACTIONS)},
        "element_id": {"type": "integer"},
        "text": {"type": "string"},
        "url": {"type": "string"},
        "answer": {"type": "string"},
    },
    "required": ["thought", "action", "element_id", "text", "url", "answer"],
    "additionalProperties": False,
}


class InvalidAction(ValueError):
    pass


@dataclass(frozen=True)
class Action:
    action: str
    element_id: int = -1
    text: str = ""
    url: str = ""
    answer: str = ""
    thought: str = ""

    def key(self) -> tuple:
        return (self.action, self.element_id, self.text, self.url)

    def describe(self) -> str:
        if self.action == "click":
            return f"click [{self.element_id}]"
        if self.action == "type":
            return f'type "{self.text}" into [{self.element_id}]'
        if self.action == "select":
            return f'select "{self.text}" in [{self.element_id}]'
        if self.action == "goto":
            return f"goto {self.url}"
        if self.action == "scroll":
            return f"scroll {self.text or 'down'}"
        if self.action == "done":
            return f'done: "{self.answer}"'
        return self.action

    def to_dict(self) -> dict:
        return asdict(self)


def parse_action(data: dict, element_ids: set[int]) -> Action:
    """Validate the model's JSON against the current page. Errors are shown to the model on the next step."""
    name = str(data.get("action", "")).strip().lower()
    if name not in ACTIONS:
        raise InvalidAction(f"unknown action {name!r}; use one of {', '.join(ACTIONS)}")
    try:
        element_id = int(data.get("element_id", -1))
    except (TypeError, ValueError):
        element_id = -1
    action = Action(
        action=name,
        element_id=element_id,
        text=str(data.get("text") or ""),
        url=str(data.get("url") or "").strip(),
        answer=str(data.get("answer") or "").strip(),
        thought=str(data.get("thought") or "").strip(),
    )
    if name in ("click", "type", "select") and element_id not in element_ids:
        raise InvalidAction(f"element [{element_id}] is not on the current page")
    if name in ("type", "select") and not action.text:
        raise InvalidAction(f"{name} needs text")
    if name == "goto" and not action.url:
        raise InvalidAction("goto needs a url")
    if name == "scroll" and action.text.lower() not in ("", "up", "down"):
        raise InvalidAction('scroll text must be "up" or "down"')
    return action
