"""The application rules ApplyDesk serves to the agent, one topic at a time."""

from importlib import resources

from .tool_catalog import RULE_TOPICS


def read_rules(data):
    """Return one topic's rules with the list of all topics."""
    topic = data["topic"]
    if topic not in RULE_TOPICS:
        raise ValueError("Choose a topic: " + ", ".join(RULE_TOPICS))
    text = resources.files("applydesk").joinpath("rules", topic + ".md").read_text(encoding="utf-8")
    return {"topic": topic, "rules": text, "topics": RULE_TOPICS}
