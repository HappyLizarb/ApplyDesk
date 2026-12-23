"""One job at a time inside the open run: its start, its outcome and its single submission."""

from .agent_contract import object_fields, string
from .applicant_answers import job_profile
from .application_history import filled_jobs, previous_applications
from .employer_accounts import EmployerAccounts
from .public_source import listing
from .run_records import candidate_jobs
from .storage import now
from .submission_ledger import attempt_key, finish_attempt, release_submission, reserve_submission
from .submission_pace import platform, require_company_room, seconds_until_open
from .tool_catalog import SUBMISSION_OUTCOMES

OUTCOMES = {"needs_input": "needs_review", "filled": "manual_review", "skipped": "skipped"}  # Agent outcome -> tracker status.
ENDED_EARLY = "The run ended before this application finished."


class HubJobs:
    """Job tools of the open run; every call names the run and the job it acts on."""

    def __init__(self, runs):
        self.runs, self.w = runs, runs.w

    def begin(self, session_id, data):
        """Start one eligible job with a checked resume and return everything needed to fill its form."""
        object_fields(data, ["run_id", "job_id", "resume_id"])
        with self.runs.lock:
            run = self.runs.current(session_id, data["run_id"])
            if run["current_job"]:
                raise ValueError("Another job is in progress. Record its outcome or submission first.")
            if run["remaining_count"] == 0:
                raise ValueError("This run's count is used up.")
            if self.w.profile()["confirmed"] is not True:
                raise ValueError("The profile changed and is not confirmed. Ask the user to confirm it in Profile, then try again.")
            job = self._eligible(string(data["job_id"], 100))
            if run["mode"] == "submit":
                require_company_room(self.w, job)
            resume = self._resume(run, string(data["resume_id"], 200))
            self.w.store.begin_preparation(job["id"])
            self.w.store.job(job["id"], resume_id=resume["document_id"])
            self.w.store.event(job["id"], "Your agent started this application.")
            run.update(current_job=job["id"], job_started_at=now())
            self.runs.save(run)
            return self._brief(run, self.w.store.get("job", job["id"]), resume)

    def outcome(self, session_id, data):
        """Close the job without a submission: it needs the user's input, was filled, or was skipped."""
        object_fields(data, ["run_id", "job_id", "outcome", "note"])
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            outcome, note = data["outcome"], string(data["note"], 2000)
            if outcome not in OUTCOMES:
                raise ValueError("Use outcome needs_input, filled or skipped.")
            if outcome == "filled" and run["mode"] != "fill_only":
                raise ValueError("Use filled only in a fill-only run; in a submit run, reserve the submission instead.")
            if job["status"] == "submitting":
                raise ValueError("A submission is reserved for this job. Record what happened with record_submission.")
            status = OUTCOMES[outcome]
            self.w.store.job(job["id"], status=status, exceptions=[note] if status == "needs_review" else [])
            self.w.store.event(job["id"], note)
            return self._finish(run, job["id"], outcome, note)

    def reserve(self, session_id, data):
        """Reserve this listing's one submission within the run's count, right before clicking Submit."""
        object_fields(data, ["run_id", "job_id"])
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            if run["mode"] != "submit":
                raise ValueError("This is a fill-only run. Leave the form for the user and record outcome filled.")
            attempt = reserve_submission(self.w, run, job)
            self.runs.save(run)
            return {"job_id": job["id"], "attempt_id": attempt["id"], "status": "reserved",
                    "next": "Click the form's final submit control once, then call record_submission."}

    def record_submission(self, session_id, data):
        """Record what the agent saw after its one click; only a quoted confirmation counts as submitted."""
        object_fields(data, ["run_id", "job_id", "outcome", "quote"])
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            attempt = self.w.store.get("submission_attempt", attempt_key(job))
            if not attempt or attempt["status"] != "submitting" or attempt["run_id"] != run["id"]:
                raise ValueError("No submission is reserved for this job. Reserve it before clicking Submit.")
            outcome = data["outcome"]
            if outcome not in SUBMISSION_OUTCOMES:
                raise ValueError("Use outcome submitted, not_sent or unknown.")
            quote = string(data["quote"], 2000, empty=outcome == "unknown")
            if outcome == "not_sent":
                message = release_submission(self.w, job, quote)
                self.runs.save(run)
                return {"job_id": job["id"], "status": "needs_review", "issues": [message],
                        "next": "Fix the field and reserve again, or record outcome needs_input."}
            status = "submitted" if outcome == "submitted" else "submission_unknown"
            finish_attempt(self.w, job, attempt, status, {"confirmed": outcome == "submitted", "quote": quote, "reported_by": "agent"})
            return self._finish(run, job["id"], status, quote)

    def in_progress(self, session_id, data):
        """The open run and the job it has in progress, as named by the call."""
        run = self.runs.current(session_id, data["run_id"])
        if not run["current_job"] or run["current_job"] != data["job_id"]:
            raise ValueError("This job is not in progress in the run. Call begin_job first.")
        return run, self.w.store.get("job", run["current_job"])

    def abandon(self, run):
        """Close a job left in progress when its run ends; a reserved click becomes an uncertain submission."""
        job_id = run["current_job"]
        job = self.w.store.get("job", job_id) if job_id else None
        if not job:
            return None
        attempt = self.w.store.get("submission_attempt", attempt_key(job))
        if attempt and attempt["status"] == "submitting":
            finish_attempt(self.w, job, attempt, "submission_unknown", {})
        else:
            self.w.store.job(job_id, status="needs_review", exceptions=[ENDED_EARLY])
            self.w.store.event(job_id, ENDED_EARLY)
        run["current_job"] = None
        return job_id

    def _finish(self, run, job_id, status, note):
        """Add the job's result to the run and free the run for its next job."""
        run["results"].append({"job_id": job_id, "status": status, "note": note})
        run["current_job"] = None
        self.runs.save(run)
        return {"job_id": job_id, "status": status, "run": self.runs.report(run)}

    def _eligible(self, job_id):
        """A saved listing that is not removed, submitted, skipped or already attempted."""
        if not self.w.store.get("job", job_id) or not candidate_jobs(self.w, [job_id]):
            raise ValueError("This job can't be applied to: it is removed, submitted, skipped, already attempted, "
                             "or has no saved listing. Save the listing with save_job first.")
        return self.w.store.get("job", job_id)

    def _resume(self, run, resume_id):
        """A resume whose original file is unchanged since the run started."""
        if resume_id not in run["resume_hashes"]:
            raise ValueError("Choose a resume listed in workspace_overview when the run started.")
        record = self.w.resumes.selected(resume_id, run["resume_hashes"][resume_id])
        path = self.w.docs.source_file(record, for_upload=True)
        return {"document_id": record["id"], "filename": record["filename"], "category": record["category"],
                "path": str(path), "sha256": record["source_sha256"]}

    def _brief(self, run, job, resume):
        """The job's listing, its resume file, the saved sign-in name and this employer's form answers."""
        url, description = listing(job)
        account = EmployerAccounts(self.w).display(job)
        earlier = {"earlier_form": "A form for this job was already filled for the user to submit. Before you continue, ask whether "
                                   "they sent it. If they did, record needs_input with the note 'Mark this job Submitted', then ask "
                                   "them to do that in Applications; they cannot while the job is in progress."} if job["id"] in filled_jobs(self.w) else {}
        return {"run": self.runs.report(run), "resume": resume, **earlier,
                "job": {"job_id": job["id"], "company": job["company"], "title": job["title"], "url": url, "description": description},
                "pace": {"platform": platform(job), "seconds_until_submission_allowed": seconds_until_open(self.w, job)},
                "account": {"username": account.get("account", ""), "sign_in_site": account.get("account_origin", ""),
                            "has_password": account.get("has_password", False)},
                "applicant": job_profile(self.w.profile(), job, previous_applications(self.w, job))}
