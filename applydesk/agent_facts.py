"""Save profile facts the agent submits over MCP."""

from .agent_contract import object_fields, string
from .profile_evidence import check_veteran, fact_identity, save_evidence
from .tool_catalog import FACT_KINDS

MAX_FACTS, MAX_RETRACTIONS = 20, 100


def record_facts(workspace, data):
    """Validate submitted facts and retractions, then save them as one profile revision."""
    object_fields(data, ["facts", "retract_ids"])
    facts = _facts(data["facts"])
    with workspace.lock:
        retractions = _retractions(data["retract_ids"], workspace.profile())
        if {fact["id"] for fact in facts} & {item["id"] for item in retractions}:
            raise ValueError("A fact cannot be saved and retracted in the same call.")
        return save_evidence(workspace, facts, retractions, [])


def _facts(values):
    """Each fact keeps the agent's stated basis as its source."""
    if not isinstance(values, list) or len(values) > MAX_FACTS:
        raise ValueError(f"Record at most {MAX_FACTS} facts at a time.")
    facts = {}
    for value in values:
        object_fields(value, ["text", "kind", "basis"])
        kind, claim = string(value["kind"], 50), string(value["text"], 2000)
        if kind not in FACT_KINDS:
            raise ValueError("Choose a supported fact kind: " + ", ".join(FACT_KINDS) + ".")
        check_veteran(kind, claim)
        identity = fact_identity(kind, claim)
        source = {"role": "agent", "origin": "mcp", "basis": string(value["basis"], 2000)}
        facts[identity] = {"id": identity, "text": claim, "kind": kind, "confirmed": True, "sources": [source]}
    return list(facts.values())


def _retractions(values, profile):
    """Only facts already saved in the profile can be retracted."""
    if not isinstance(values, list) or len(values) > MAX_RETRACTIONS:
        raise ValueError(f"Retract at most {MAX_RETRACTIONS} facts at a time.")
    existing = {item["id"] for item in profile.get("chat_evidence", [])}
    identities = list(dict.fromkeys(string(value, 100) for value in values))
    if any(identity not in existing for identity in identities):
        raise ValueError("A retraction must name an existing saved fact ID.")
    return [{"id": identity} for identity in identities]
