"""Application run records: counts from durable attempts and restart recovery."""

from .submission_ledger import finish_attempt
from .storage import now

REPORT_FIELDS = ("id", "mode", "limit", "status", "submitted_count", "attempted_count", "uncertain_count",
                 "filled_count", "remaining_count", "interrupted_jobs")


def run_report(run):
    """Share a run's counts and status without its full results."""
    return {key: run[key] for key in REPORT_FIELDS if key in run}


def save_run(workspace, run, interrupted_job_ids=()):
    """Report counts and each interrupted job's outcome from durable submission attempts."""
    attempts = [item for item in workspace.store.all("submission_attempt") if item["run_id"] == run["id"]]
    if interrupted_job_ids:
        by_job = {item["job_id"]: item for item in attempts}
        run["interrupted_jobs"] = [
            {"job_id": job_id, "submission_status": by_job.get(job_id, {}).get("status", "not_attempted"),
             "receipt_confirmed": (by_job.get(job_id, {}).get("receipt") or {}).get("confirmed") is True}
            for job_id in interrupted_job_ids]
    else:
        run.pop("interrupted_jobs", None)
    run.update(attempted_count=len(attempts), submitted_count=sum(item["status"] == "submitted" for item in attempts),
               uncertain_count=sum(item["status"] in {"submitting", "submission_unknown"} for item in attempts))
    # A fill-only run spends its count on filled forms, since it never submits.
    used = len(attempts)
    if run["mode"] == "fill_only":
        used = run["filled_count"] = sum(item["status"] == "filled" for item in run["results"])
    run["remaining_count"] = max(0, run["limit"] - used)
    run["updated_at"] = now()
    # Complete the run in the same write as its final counts, once every reservation is resolved.
    if run.get("status") == "running" and not run["remaining_count"] and not run["in_progress"]:
        run.update(status="complete", finished_at=run["updated_at"])
    workspace.store.put("application_run", run["id"], run)


def letter_used(workspace, job_id):
    """A cover letter written for a job counts as used once the job's form was filled or its Submit was clicked."""
    if workspace.store.get("job", job_id).get("cover_state") == "generated":
        workspace.store.job(job_id, cover_state="used")


def recover_attempts(workspace):
    """After a restart no click is still in flight: a reserved submission becomes uncertain."""
    for attempt in workspace.store.all("submission_attempt"):
        if attempt["status"] == "submitting":
            finish_attempt(workspace, workspace.store.get("job", attempt["job_id"]), attempt, "submission_unknown", {})
            letter_used(workspace, attempt["job_id"])
