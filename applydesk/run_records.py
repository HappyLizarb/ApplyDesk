"""Application run records: counts from durable attempts, eligible jobs and restart recovery."""

from .submission_ledger import attempt_key, finish_attempt
from .storage import now

REPORT_FIELDS = ("id", "mode", "limit", "status", "submitted_count", "attempted_count", "uncertain_count",
                 "filled_count", "remaining_count", "interrupted_job")


def run_report(run):
    """Share a run's counts and status without its full results."""
    return {key: run[key] for key in REPORT_FIELDS if key in run}


def save_run(workspace, run, interrupted_job_id=None):
    """Report counts and any interrupted job's outcome from durable submission attempts."""
    attempts = [item for item in workspace.store.all("submission_attempt") if item["run_id"] == run["id"]]
    if interrupted_job_id:
        attempt = next((item for item in attempts if item["job_id"] == interrupted_job_id), {})
        run["interrupted_job"] = {"job_id": interrupted_job_id, "submission_status": attempt.get("status", "not_attempted"),
                                  "receipt_confirmed": (attempt.get("receipt") or {}).get("confirmed") is True}
    else:
        run.pop("interrupted_job", None)
    run.update(attempted_count=len(attempts), submitted_count=sum(item["status"] == "submitted" for item in attempts),
               uncertain_count=sum(item["status"] in {"submitting", "submission_unknown"} for item in attempts))
    # A fill-only run spends its count on filled forms, since it never submits.
    used = len(attempts)
    if run.get("mode") == "fill_only":
        used = run["filled_count"] = sum(item.get("status") == "filled" for item in run["results"])
    run["remaining_count"] = None if run["limit"] is None else max(0, run["limit"] - used)
    run["updated_at"] = now()
    workspace.store.put("application_run", run["id"], run)


def candidate_jobs(workspace, selected_ids=()):
    """Only complete captures are eligible; attempted or removed listings never reenter the queue."""
    candidates, identities = [], set()
    saved = workspace.store.all("job")
    ordered = [next(job for job in saved if job["id"] == identity) for identity in selected_ids] if selected_ids else saved
    for job in ordered:
        source = job.get("recommendation_source") or job.get("public_source") or {}
        identity = attempt_key(job)
        if (source.get("complete") is not True or job.get("removed_at") or job.get("manual_status") in {"submitted", "skipped"}
                or job["status"] in {"submitted", "submitting", "submission_unknown"} or identity in identities
                or workspace.store.get("submission_attempt", identity)):
            continue
        identities.add(identity)
        candidates.append(job)
    return candidates


def recover_attempts(workspace):
    """After a restart no click is still in flight: a reserved submission becomes uncertain."""
    for attempt in workspace.store.all("submission_attempt"):
        if attempt["status"] == "submitting":
            finish_attempt(workspace, workspace.store.get("job", attempt["job_id"]), attempt, "submission_unknown", {})
