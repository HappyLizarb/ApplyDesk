"""Save profile facts the agent submits over MCP."""

import hashlib

from .agent_contract import object_fields, string
from .profile import DISCLOSURES, facts_for
from .storage import now
from .tool_catalog import FACT_KINDS

MAX_FACTS, MAX_RETRACTIONS = 20, 100


def record_facts(workspace, data):
    """Validate submitted facts and retractions, then save them as one profile revision."""
    facts = _facts(data["facts"])
    with workspace.lock:
        profile = workspace.profile()
        existing = {item["id"]: item for item in profile["chat_evidence"]}
        retracted = _retractions(data["retract_ids"], existing)
        if facts.keys() & retracted.keys():
            raise ValueError("A fact cannot be saved and retracted in the same call.")

        # Veteran service has its own preference and never becomes a free-text claim.
        service = {fact["text"] for fact in facts.values() if fact["kind"] == "veteran_service"}
        prefs = profile["preferences"]
        if len(service) > 1 or (service == {"no"} and prefs["veteran"] == "yes"):
            raise ValueError("The veteran answers conflict. Ask the applicant which disclosure to use.")
        service_changed = bool(service) and prefs["veteran_service"] not in service
        if service_changed:
            prefs["veteran_service"] = next(iter(service))

        updated = {key: value for key, value in existing.items() if key not in retracted}
        claims = [key for key, fact in facts.items() if fact["kind"] != "veteran_service"]
        for key in claims:
            if key not in updated:
                updated[key] = {**facts[key], "recorded_at": now()}
        if updated != existing or service_changed:
            profile.update(chat_evidence=list(updated.values()), revision=profile["revision"] + 1)
            profile["facts"] = facts_for(profile) if profile["confirmed"] else []
            workspace.store.put("profile", "main", profile)
            workspace.flag_filled_forms()
        return {"facts": [updated[key] for key in claims], "retracted_ids": list(retracted),
                "profile_revision": profile["revision"], "veteran_service_saved": bool(service), "issues": []}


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
        if kind == "veteran_service" and claim not in DISCLOSURES:
            raise ValueError("Choose an explicit veteran service answer.")
        # Keep the stored ID stable across upgrades and case-only changes.
        identity = "chat." + hashlib.sha256((kind + "\n" + claim.casefold()).encode()).hexdigest()[:24]
        source = {"role": "agent", "origin": "mcp", "basis": string(value["basis"], 2000)}
        facts[identity] = {"id": identity, "text": claim, "kind": kind, "confirmed": True, "sources": [source]}
    return facts


def _retractions(values, existing):
    """Keep the requested order while removing duplicates and rejecting unknown IDs."""
    if not isinstance(values, list) or len(values) > MAX_RETRACTIONS:
        raise ValueError(f"Retract at most {MAX_RETRACTIONS} facts at a time.")
    identities = dict.fromkeys(string(value, 100) for value in values)
    if identities.keys() - existing.keys():
        raise ValueError("A retraction must name an existing saved fact ID.")
    return identities
