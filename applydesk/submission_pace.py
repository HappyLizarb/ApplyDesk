"""Keep applications spaced out: a wait between submissions on one platform and a limit per company."""

import math
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from .applicant_answers import PLACEHOLDER_COMPANIES, company_key, employer_names, listing_company
from .public_source import listing
from .storage import now

PLATFORM_GAP = timedelta(minutes=8)
COMPANY_LIMIT = 2  # Standing applications: submitted or uncertain, until the user removes them.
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


def overview_pace(workspace, jobs):
    """Each job's platform and its wait; removed jobs count, because their submissions were still made."""
    names = {job["id"]: platform(job) for job in jobs}
    waits = _platform_waits(workspace, names)
    return {job_id: {"platform": name, "seconds_until_submission_allowed": waits.get(name, 0)}
            for job_id, name in names.items() if name}


def _platform_waits(workspace, names=None):
    """Compute every platform's wait in one pass, reusing the overview's job-to-platform mapping when available."""
    current, waits = datetime.fromisoformat(now()), {}
    for attempt in workspace.store.all("submission_attempt"):
        elapsed = current - datetime.fromisoformat(attempt["started_at"])
        if elapsed >= PLATFORM_GAP:
            continue
        job_id = attempt["job_id"]
        if names is None:
            job = workspace.store.get("job", job_id)
            name = platform(job) if job else None
        else:
            name = names.get(job_id)
        if name:
            # A clock moved backwards never makes the wait longer than one gap.
            remaining = min(PLATFORM_GAP, PLATFORM_GAP - elapsed)
            waits[name] = max(waits.get(name, 0), math.ceil(remaining.total_seconds()))
    return waits


def seconds_until_open(workspace, job):
    """Check the current ledger again at job start and reservation, independent of earlier hints."""
    return _platform_waits(workspace).get(platform(job), 0)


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


def require_company_free(workspace, job, in_progress):
    """Refuse a job while another at its company is in progress: the two would share one employer account and its sign-in."""
    names = employer_names(job) - PLACEHOLDER_COMPANIES
    for other_id in in_progress:
        other = workspace.store.get("job", other_id)
        if other and names & employer_names(other):
            raise ValueError(f"Another job at {listing_company(job) or job.get('company')} is in progress. Start this one "
                             "after that job is recorded, or choose a job at another company.")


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
