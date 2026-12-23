"""Save a listing the agent read on the employer's site; ApplyDesk checks its shape and keeps one row per listing."""

import hashlib

from .account_scope import employer_key
from .agent_contract import object_fields, string
from .discovery import canonical_url, require_public_listing
from .public_source import validate_public_source
from .storage import now

MIN_DESCRIPTION = 150  # Characters; anything shorter is a teaser, not the complete description.


def find_duplicate(store, url):
    """Keep removed listings excluded and recognize earlier employer links for the same listing."""
    key = canonical_url(url)
    for job in store.all("job"):
        urls = [job["url"], (job.get("recommendation_source") or {}).get("employer_url"),
                (job.get("public_source") or {}).get("url")]
        if any(canonical_url(value) == key for value in urls if value):
            return job
    return None


def listing_source(data):
    """Build the saved listing from what the agent copied off the employer's page."""
    object_fields(data, ["url", "company", "title", "description"])
    description = string(data["description"], 120000)
    if len(description) < MIN_DESCRIPTION:
        raise ValueError("Copy the complete job description, including its responsibilities and requirements.")
    source = {"url": require_public_listing(string(data["url"], 2000)), "company": string(data["company"], 500),
              "title": string(data["title"], 500), "description": description,
              "description_sha256": hashlib.sha256(description.encode()).hexdigest(),
              "captured_at": now(), "complete": True, "reported_by": "agent"}
    employer_key(source)  # Refuses a placeholder employer name.
    return validate_public_source(source)


def save_listing(workspace, data):
    """Add the listing as a new tracker row, or report the row that already holds it."""
    source = listing_source(data)
    with workspace.lock, workspace.store.lock:
        previous = find_duplicate(workspace.store, source["url"])
        if previous and (previous.get("status") != "new" or previous.get("public_source")
                         or previous.get("recommendation_source") or previous.get("removed_at")):
            return {"status": "excluded" if previous.get("removed_at") else "existing", "job_id": previous["id"]}
        # A URL the user added by hand gets its listing in the same tracker row.
        job = previous or workspace.store.add_job(source["url"])
        # An account saved while the company was typed differently stays in Accounts; the user links it again to this name.
        unlink = {} if job.get("employer_account_id") in {None, employer_key(source)} else {
            "employer_account_id": None, "account": "", "account_origin": "", "has_password": False}
        job = workspace.store.job(job["id"], company=source["company"], title=source["title"],
                                  details=source["description"], details_origin="captured", public_source=source,
                                  qualification_status="unverified", progress="Saved by your agent", **unlink)
        return {"status": "existing" if previous else "added", "job_id": job["id"],
                "company": job["company"], "title": job["title"]}
