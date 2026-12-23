"""The submission ledger: one attempt per listing, reserved before Submit and closed with its observed outcome."""

import hashlib
import uuid

from .storage import now
from .submission_pace import require_open

# Tracker message for each recorded submission outcome.
OUTCOME_MESSAGES = {
    "submitted": "Application submitted; confirmation received.",
    "submission_unknown": "Submission outcome is uncertain. Check the platform before retrying; automatic retries are blocked.",
}


def attempt_key(job):
    """Platform job identity is stable across imported URLs and separate runs."""
    source = job.get("recommendation_source") or {}
    identity = f"{source['platform']}:{source['job_id']}" if source.get("job_id") else job["url"].split("#")[0]
    return hashlib.sha256(identity.encode()).hexdigest()


def finish_attempt(workspace, job, attempt, status, receipt):
    """Persist the observed outcome even after cancellation; never erase an attempted submission."""
    attempt.update(status=status, finished_at=now(), receipt=receipt)
    workspace.store.put("submission_attempt", attempt_key(job), attempt)
    workspace.store.job(job["id"], status=status, submission_receipt=receipt, progress=OUTCOME_MESSAGES[status])
    workspace.store.event(job["id"], OUTCOME_MESSAGES[status])
    return {"job_id": job["id"], "status": status, "receipt": receipt}


def reserve_submission(workspace, run, job):
    """Commit the duplicate, count and pace checks atomically, before the agent clicks Submit."""
    with workspace.lock, workspace.store.lock:
        key = attempt_key(job)
        if workspace.store.get("submission_attempt", key):
            raise ValueError("This listing already has a submission attempt. Check its receipt; it is never submitted twice.")
        used = sum(item.get("run_id") == run["id"] for item in workspace.store.all("submission_attempt"))
        if used >= run["limit"]:
            raise ValueError("This run's count is used up. Nothing more can be submitted in it.")
        require_open(workspace, job)
        attempt = {"id": uuid.uuid4().hex, "run_id": run["id"], "job_id": job["id"],
                   "status": "submitting", "started_at": now()}
        workspace.store.put("submission_attempt", key, attempt)
        workspace.store.job(job["id"], status="submitting", progress="Submitting once…")
        return attempt


def release_submission(workspace, job, quote):
    """Return the slot when the employer's form visibly refused the click; the release stays on record."""
    key = attempt_key(job)
    attempt = workspace.store.get("submission_attempt", key) or {}
    message = "The employer's form did not send the application: " + quote
    workspace.store.release_unissued(job["id"], key, attempt.get("id"), message)
    return message
