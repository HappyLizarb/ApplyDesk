"""Answer "have you applied here before?" from the applications in the tracker."""

from datetime import datetime

from .applicant_answers import PLACEHOLDER_COMPANIES, company_key, employer_names, listing_company

# Tracker edits that say whether the application was sent; Skipped and Needs input do not.
SENT_MARKS = ("Manually marked Submitted.", "Manually marked Not started.", "Manually marked Draft.")


def previous_applications(workspace, job):
    """Whether an application to this job's company was sent before, with each role and date.

    A definite No needs a tracker without open questions; anything unclear is "uncertain", so the agent asks.
    """
    company = listing_company(job)
    name = company_key(company)
    if name in PLACEHOLDER_COMPANIES:
        return []
    filled = filled_jobs(workspace)
    dates = {item["job_id"]: item["started_at"] for item in workspace.store.all("submission_attempt")}
    sent, uncertain, unnamed = [], [], []
    # Removed or skipped rows still count: hiding or withdrawing an application does not undo it.
    for other in workspace.store.all("job"):
        states = {other["status"], other.get("manual_status")}
        if other["id"] == job["id"] or other.get("manual_status") in {"new", "draft"}:
            continue  # The user says that this one was never sent.
        names, role = employer_names(other), other.get("title") or "unnamed role"
        if name not in names:
            if "submitted" in states and names <= PLACEHOLDER_COMPANIES:
                unnamed.append(f"an application marked Submitted has no company ({other['url']})")
        elif "submitted" in states or _marked_sent(other):
            sent.append(f"{role} ({_day(other, dates)})")
        elif other["status"] == "submission_unknown":
            uncertain.append(f"{role} ({_day(other, dates)}) may or may not have been received")
        elif other["id"] in filled and other.get("manual_status") != "skipped":
            uncertain.append(f"{role} was filled for the user to submit")
    if sent:
        answer = "yes. " + "; ".join(sorted(sent)) + "."
    elif uncertain or unnamed:
        answer = "uncertain. " + "; ".join(sorted(uncertain) + unnamed) + "."
    elif name in {company_key(row.get("company", "")) for row in workspace.profile().get("experiences", [])}:
        answer = "uncertain. The user worked there, and how they applied is not saved."
    else:
        answer = f"no. Interviewed or assessed by {company} before: no."
    return [("application.previous_applications", f"Applied to {company} before: {answer}")]


def filled_jobs(workspace):
    """Jobs whose forms the agent filled for the user to submit; only the user knows whether they were sent."""
    return {result["job_id"] for run in workspace.store.all("application_run") for result in run.get("results", [])
            if result.get("status") == "filled"}


def _marked_sent(job):
    """Whether the user marked it Submitted, even if a later edit says Skipped or Needs input."""
    marks = [entry["message"] for entry in job.get("history", []) if entry["message"] in SENT_MARKS]
    return marks[-1:] == [SENT_MARKS[0]]


def _day(job, dates):
    """The day of a recorded submission; for one the user marked, only the marking day is known."""
    if job["id"] in dates:
        return _local_day(dates[job["id"]])
    marked = next((entry["at"] for entry in reversed(job.get("history", [])) if entry["message"] == SENT_MARKS[0]), None)
    return f"marked submitted on {_local_day(marked)}; the actual date is not saved" if marked else "date not saved"


def _local_day(timestamp):
    return datetime.fromisoformat(timestamp).astimezone().date().isoformat()
