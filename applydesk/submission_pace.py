"""Keep applications spaced out: a wait between submissions on one platform and a limit per company."""

import math
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from .applicant_answers import PLACEHOLDER_COMPANIES, company_key, employer_names, listing_company
from .public_source import listing
from .storage import now

PLATFORM_GAP = timedelta(minutes=8)
COMPANY_LIMIT = 2  # Standing applications: submitted or uncertain, and not removed or marked Skipped.
STANDING = {"submitted", "submitting", "submission_unknown"}
PLATFORMS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "smartrecruiters.com", "icims.com",
             "jobvite.com", "successfactors.com", "workable.com", "rippling.com")


def platform(job):
    """The recruiting system that receives the application, or the employer's own site."""
    parsed = urlparse(listing(job)[0])
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if "gh_jid" in parse_qs(parsed.query):  # Greenhouse forms embedded in an employer's page carry this ID.
        return "greenhouse.io"
    return next((name for name in PLATFORMS if host == name or host.endswith("." + name)), host)


def seconds_until_open(workspace, job):
    """Seconds until this job's platform may receive another application."""
    current, target, wait = datetime.fromisoformat(now()), platform(job), 0
    for attempt in workspace.store.all("submission_attempt"):
        elapsed = current - datetime.fromisoformat(attempt["started_at"])
        if elapsed >= PLATFORM_GAP:
            continue
        other = workspace.store.get("job", attempt["job_id"])
        if other and platform(other) == target:
            # A clock moved backwards never makes the wait longer than one gap.
            wait = max(wait, math.ceil(min(PLATFORM_GAP, PLATFORM_GAP - elapsed).total_seconds()))
    return wait


def require_company_room(workspace, job):
    """Refuse another application to a company that already has its limit of standing ones."""
    company = listing_company(job) or job.get("company") or ""
    name = company_key(company)
    if name in PLACEHOLDER_COMPANIES:
        return
    standing = sum(other["id"] != job["id"] and name in employer_names(other) and _standing(other)
                   for other in workspace.store.all("job"))
    if standing >= COMPANY_LIMIT:
        raise ValueError(f"{company} already has {standing} standing applications; the limit is {COMPANY_LIMIT}. "
                         "Choose a job at another company.")


def require_open(workspace, job):
    """Check both limits right before a submission is reserved."""
    require_company_room(workspace, job)
    wait = seconds_until_open(workspace, job)
    if wait:
        raise ValueError(f"Do not click Submit yet. The last application on {platform(job)} was less than "
                         f"{PLATFORM_GAP.seconds // 60} minutes ago. Wait {wait} seconds, then reserve again.")


def _standing(job):
    """The user's own tracker edit comes before the recorded status."""
    return not job.get("removed_at") and (job.get("manual_status") or job["status"]) in STANDING
