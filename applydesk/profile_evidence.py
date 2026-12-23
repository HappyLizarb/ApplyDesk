"""Save confirmed profile facts from the user's agent as one profile revision."""

import hashlib

from .profile import DISCLOSURES, facts_for
from .storage import now


def fact_identity(kind, claim):
    """Derive a stable ID so the same fact recorded twice stays one entry."""
    # The "chat." prefix matches IDs saved by earlier versions, so re-recording a fact never duplicates it.
    return "chat." + hashlib.sha256((kind + "\n" + claim.casefold()).encode()).hexdigest()[:24]


def check_veteran(kind, claim):
    """A veteran_service fact must be one of the explicit disclosure answers."""
    if kind == "veteran_service" and claim not in DISCLOSURES:
        raise ValueError("Choose an explicit veteran service answer.")


def save_evidence(workspace, facts, retractions, issues):
    """Atomically save evidence and its profile revision before invalidating old readiness."""
    profile = workspace.profile()
    service = {fact["text"] for fact in facts if fact["kind"] == "veteran_service"}
    facts = [fact for fact in facts if fact["kind"] != "veteran_service"]
    if len(service) > 1 or (service == {"no"} and profile["preferences"]["veteran"] == "yes"):
        raise ValueError("The veteran answers conflict. Ask the applicant which disclosure to use.")
    service_changed = bool(service) and profile["preferences"]["veteran_service"] not in service
    if service_changed:
        profile["preferences"]["veteran_service"] = next(iter(service))
    existing = {item["id"]: item for item in profile.get("chat_evidence", [])}
    updated = {key: value for key, value in existing.items() if key not in {item["id"] for item in retractions}}
    for fact in facts:
        updated[fact["id"]] = existing.get(fact["id"], {**fact, "recorded_at": now()})
    if updated != existing or service_changed:
        profile.update(chat_evidence=list(updated.values()), revision=profile["revision"] + 1)
        profile["facts"] = facts_for(profile) if profile["confirmed"] else []
        workspace.store.put("profile", "main", profile)
        workspace.flag_filled_forms()
    return {"facts": [updated[item["id"]] for item in facts], "retracted_ids": [item["id"] for item in retractions],
            "profile_revision": profile["revision"], "veteran_service_saved": bool(service), "issues": issues}
