"""Manage simultaneous drafts and their outcomes, with at most one pending Submit click per run."""

from pathlib import Path

from .agent_contract import string
from .applicant_answers import job_profile
from .application_history import filled_jobs, previous_applications
from .cover_letter import letter_name, letter_pdf, letter_text
from .document_deletion import DocumentDeletion
from .employer_accounts import EmployerAccounts
from .job_uploads import own_letter, stage_letter, stage_resume, staged_file, sync_transcripts, unstage, written_letter
from .public_source import listing
from .run_records import letter_used
from .storage import now
from .submission_ledger import attempt_key, finish_attempt, reserve_submission
from .submission_pace import platform, require_company_free, require_company_room, seconds_until_open
from .tool_catalog import MAX_IN_PROGRESS, SUBMISSION_OUTCOMES

# Agent outcome -> tracker status. A skipped job is also removed from the tracker, so that status only stays on its record.
OUTCOMES = {"needs_input": "needs_review", "filled": "manual_review", "skipped": "skipped"}
ENDED_EARLY = "The run ended before this application finished."
UNCONFIRMED = "The profile changed and is not confirmed. Ask the user to confirm it in Profile, then try again."
RESERVED = "A submission is reserved for this job. Record what happened with record_submission."
RESERVED_ELSEWHERE = ("A submission is reserved for another job in this run. Record what happened to it with "
                      "record_submission before reserving this one.")


class HubJobs:
    """Job tools of the open run; every call names the run and the job it acts on."""

    def __init__(self, runs):
        self.runs, self.w = runs, runs.w

    def release_uploads(self, run, job_id=None):
        """Revoke one job's files or the entire run's files, returning whether any permissions were listed."""
        entries = run.get("in_progress") or {}
        if job_id:
            self.w.staging.for_job(job_id).clear()
            self.w.staging.prune()
            targets = [entries[job_id]] if job_id in entries else []
        else:
            self.w.staging.clear()
            targets = entries.values()
        listed = False
        for entry in targets:
            entry.pop("profile_revision", None)
            entry.pop("transcript_ids", None)
            listed |= entry.pop("upload_hashes", None) is not None
        return listed

    def begin(self, session_id, data):
        """Start one eligible job with a checked resume and return everything needed to fill its form."""
        with self.runs.lock:
            run = self.runs.current(session_id, data["run_id"])
            job_id = string(data["job_id"], 100)
            self._require_slot(run, job_id)
            profile = self._confirmed_profile()
            job = self._eligible(job_id)
            require_company_free(self.w, job, run["in_progress"])
            if run["mode"] == "submit":
                require_company_room(self.w, job)
            staging = self.w.staging.for_job(job_id)
            staging.clear()
            entry = {"started_at": now()}
            try:
                resume = stage_resume(self.w, run, staging, string(data["resume_id"], 200))
                letter = written_letter(self.w, staging, job)
                # The upload hook reads this from the saved run: only these paths, and only while their bytes match.
                entry["upload_hashes"] = {item["path"]: item["sha256"] for item in (resume, letter) if item}
                transcripts = sync_transcripts(self.w, staging, entry, profile)
                entry["profile_revision"] = profile["revision"]
                started = self.w.store.begin_preparation(job_id, resume_id=resume["document_id"])
                run["in_progress"][job_id] = entry
                self.runs.save(run)
                brief = self._brief(run, started, resume, transcripts, letter, profile)
            except BaseException:
                self.release_uploads(run, job_id)
                raise
            self._discard_earlier_resume(job.get("resume_id"), resume["document_id"])
            return brief

    def _require_slot(self, run, job_id):
        """A new job needs both a concurrency slot and space in the user's requested count."""
        entries = run["in_progress"]
        if job_id in entries:
            raise ValueError("This job is already in progress in the run.")
        if len(entries) >= MAX_IN_PROGRESS:
            raise ValueError(f"{MAX_IN_PROGRESS} jobs are in progress, the most at one time. "
                             "Record an outcome or a submission first.")
        if run["remaining_count"] == 0:
            raise ValueError("This run's count is used up.")
        if run["remaining_count"] <= self._uncounted(run):
            raise ValueError("The jobs in progress use the rest of this run's count. Record an outcome or a submission first.")

    def _uncounted(self, run):
        """Jobs in progress that have not used the run's count yet; a reserved submission already has."""
        return sum((self.w.store.get("job", job_id) or {}).get("status") != "submitting" for job_id in run["in_progress"])

    def _discard_earlier_resume(self, earlier, current):
        """A resume the user replaced was kept while this job named it; once the job names another, the older file can go."""
        if earlier and earlier != current:
            try:
                DocumentDeletion(self.w).discard_replaced(earlier)
            except (OSError, RuntimeError, ValueError):
                pass  # The job has begun; a file that could not be removed now is only kept longer.

    def outcome(self, session_id, data):
        """Close the job without a submission: it needs the user's input, was filled, or was skipped and leaves the tracker."""
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            outcome, note = data["outcome"], string(data["note"], 2000)
            if outcome not in OUTCOMES:
                raise ValueError("Use outcome needs_input, filled or skipped.")
            if outcome == "filled" and run["mode"] != "fill_only":
                raise ValueError("Use filled only in a fill-only run; in a submit run, reserve the submission instead.")
            if job["status"] == "submitting":
                raise ValueError(RESERVED)
            if outcome == "filled":
                self._require_current_answers(run, job)
            status = OUTCOMES[outcome]
            self.w.store.job(job["id"], status=status, exceptions=[note] if status == "needs_review" else [], event=note)
            result = self._finish(run, job["id"], outcome, note)
            if outcome == "skipped":
                # Removed only now that the run has let go of the job. The record stays, so the listing is never saved or begun again.
                self.w.store.remove_jobs([job["id"]])
            return result

    def write_cover_letter(self, session_id, data):
        """Save the letter the agent wrote for the job in progress as a PDF it may attach; writing again replaces it."""
        with self.runs.lock:
            run, job = self.in_progress(session_id, data, reserved_error=RESERVED)
            profile = self._confirmed_profile()
            text, filename = letter_text(data["text"]), letter_name(profile["identity"])
            try:
                record = self.w.docs.save_letter(job["id"], filename, letter_pdf(profile["identity"], text), text)
            except ValueError:
                raise
            except Exception:
                # A renderer's own words can name files in the data folder, and the agent is shown this message.
                raise RuntimeError("ApplyDesk could not make a PDF of the cover letter. Record needs_input and tell the user "
                                   "that the cover letter could not be created.") from None
            earlier = own_letter(self.w, job)
            staging, entry = self.w.staging.for_job(job["id"]), run["in_progress"][job["id"]]
            try:
                path = stage_letter(self.w, staging, record)
            except BaseException:
                self.w.docs.remove_upload(record["id"])
                raise
            entry.setdefault("upload_hashes", {})[path] = record["sha256"]
            if earlier:
                unstage(staging, entry, earlier["id"])
            self.w.store.job(job["id"], cover_id=record["id"], cover_state="generated",
                             event="Your agent wrote a cover letter for this application.")
            self.runs.save(run)
            if earlier:  # Last, because nothing may still name the letter that this one replaced.
                DocumentDeletion(self.w).discard_replaced(earlier["id"])
            return {"document_id": record["id"], "filename": Path(path).name, "path": path, "sha256": record["sha256"]}

    def reserve(self, session_id, data):
        """Reserve this listing's one submission within the run's count, right before clicking Submit."""
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            if run["mode"] != "submit":
                raise ValueError("This is a fill-only run. Leave the form for the user and record outcome filled.")
            if job["status"] == "submitting":
                raise ValueError(RESERVED)
            if self._uncounted(run) < len(run["in_progress"]):  # One click at a time: its result is recorded before the next.
                raise ValueError(RESERVED_ELSEWHERE)
            self._require_current_answers(run, job)
            attempt = reserve_submission(self.w, run, job)
            self.runs.save(run)
            return {"job_id": job["id"], "attempt_id": attempt["id"], "status": "reserved",
                    "next": "Click the form's final submit control once, then call record_submission."}

    def record_submission(self, session_id, data):
        """Record what the agent saw after its one click; only a quoted confirmation counts as submitted."""
        with self.runs.lock:
            run, job = self.in_progress(session_id, data)
            key = attempt_key(job)
            attempt = self.w.store.get("submission_attempt", key)
            if not attempt or attempt["status"] != "submitting" or attempt["run_id"] != run["id"]:
                raise ValueError("No submission is reserved for this job. Reserve it before clicking Submit.")
            outcome = data["outcome"]
            if outcome not in SUBMISSION_OUTCOMES:
                raise ValueError("Use outcome submitted, not_sent or unknown.")
            quote = string(data["quote"], 2000, empty=outcome == "unknown")
            if outcome == "not_sent":
                message = "The employer's form did not send the application: " + quote
                self.w.store.release_unissued(job["id"], key, attempt["id"], message)
                self.runs.save(run)
                return {"job_id": job["id"], "status": "needs_review", "issues": [message],
                        "next": "Fix the field and reserve again, or record outcome needs_input."}
            status = "submitted" if outcome == "submitted" else "submission_unknown"
            finish_attempt(self.w, job, attempt, status, {"confirmed": outcome == "submitted", "quote": quote, "reported_by": "agent"})
            return self._finish(run, job["id"], status, quote)

    def in_progress(self, session_id, data, *, reserved_error=None):
        """Find the named job and reject edits that cannot follow a reserved submission."""
        run = self.runs.current(session_id, data["run_id"])
        job_id = data["job_id"]
        if not isinstance(job_id, str) or job_id not in run["in_progress"]:
            raise ValueError("This job is not in progress in the run. Call begin_job first.")
        job = self.w.store.get("job", job_id)
        if reserved_error and job["status"] == "submitting":
            raise ValueError(reserved_error)
        return run, job

    def abandon(self, run):
        """Close every job left in progress when its run ends; a reserved click becomes an uncertain submission."""
        self.release_uploads(run)
        interrupted = []
        for job_id in run["in_progress"]:
            job = self.w.store.get("job", job_id)
            if not job:
                continue
            attempt = self.w.store.get("submission_attempt", attempt_key(job))
            if attempt and attempt["status"] == "submitting":
                finish_attempt(self.w, job, attempt, "submission_unknown", {})
                letter_used(self.w, job_id)
            else:
                self.w.store.job(job_id, status="needs_review", exceptions=[ENDED_EARLY], event=ENDED_EARLY)
            interrupted.append(job_id)
        return interrupted

    def _finish(self, run, job_id, status, note):
        """Add the job's result to the run and make room for another job; the other jobs in progress keep their files."""
        if status in {"submitted", "submission_unknown", "filled"}:  # The job's cover letter is on a sent or filled form.
            letter_used(self.w, job_id)
        run["results"].append({"job_id": job_id, "status": status, "note": note})
        self.release_uploads(run, job_id)
        del run["in_progress"][job_id]
        self.runs.save(run)
        return {"job_id": job_id, "status": status, "run": self.runs.report(run)}

    def _eligible(self, job_id):
        """Check just the requested job and its submission ledger entry, including imported listings."""
        job = self.w.store.get("job", job_id) or {}
        source = job.get("recommendation_source") or job.get("public_source") or {}
        if (source.get("complete") is not True or job.get("removed_at") or job.get("manual_status") == "submitted"
                or job["status"] in {"submitted", "submitting", "submission_unknown"}
                or self.w.store.get("submission_attempt", attempt_key(job))):
            raise ValueError("This job can't be applied to: it is removed, submitted, already attempted, "
                             "or has no saved listing. Save the listing with save_job first.")
        return job

    def _confirmed_profile(self):
        """Only confirmed answers may be used in an application."""
        profile = self.w.profile()
        if profile["confirmed"] is not True:
            raise ValueError(UNCONFIRMED)
        return profile

    def _require_current_answers(self, run, job):
        """A changed profile needs a fresh review of this job's form before either kind of completion."""
        if self._confirmed_profile()["revision"] != run["in_progress"][job["id"]].get("profile_revision"):
            raise ValueError("Profile changed. Call refresh_job, review the affected fields and files in the same "
                             "draft, then repeat the final visual check before trying again.")

    def refresh(self, session_id, data):
        """Reissue job-specific answers and school files without reopening or restarting the application."""
        with self.runs.lock:
            run, job = self.in_progress(session_id, data, reserved_error=RESERVED)
            profile = self._confirmed_profile()
            applicant = job_profile(profile, job, previous_applications(self.w, job, profile=profile))
            entry = run["in_progress"][job["id"]]
            previous = entry.get("transcript_ids", {})
            # A failed save must leave the active draft on its earlier revision.
            updated = {**entry, "upload_hashes": dict(entry["upload_hashes"]), "profile_revision": profile["revision"]}
            staging = self.w.staging.for_job(job["id"])
            files = sync_transcripts(self.w, staging, updated, profile)
            current = updated["transcript_ids"]
            changed = sorted(key for key in previous.keys() | current.keys() if previous.get(key) != current.get(key))
            saved = {**run, "in_progress": {**run["in_progress"], job["id"]: updated}}
            self.runs.save(saved)
            run.update(saved)
            staged = {"resume": staged_file(staging, updated, job.get("resume_id")),
                      "cover_letter": staged_file(staging, updated, (own_letter(self.w, job) or {}).get("id"))}
            return {"job_id": job["id"], "applicant": applicant, **{key: file for key, file in staged.items() if file},
                    "transcripts": files, "changed_school_ids": changed,
                    "next": "Review changed answers and attachments in the same draft. Repeat the final visual check."}

    def _brief(self, run, job, resume, transcripts, letter, profile):
        """The job's listing, the files it may attach, the saved sign-in name and this employer's form answers."""
        url, description = listing(job)
        accounts = EmployerAccounts(self.w)
        account = accounts.display(job)
        filled = filled_jobs(self.w)
        previous = previous_applications(self.w, job, profile=profile, filled=filled)
        earlier = {"earlier_form": "A form for this job was already filled for the user to submit. Before you continue, ask whether "
                                   "they sent it. If they did, record needs_input with the note 'Mark this job Submitted', then ask "
                                   "them to do that in Applications; they cannot while the job is in progress."} if job["id"] in filled else {}
        return {"run": self.runs.report(run), "resume": resume, "transcripts": transcripts,
                **({"cover_letter": letter} if letter else {}), **earlier,
                "job": {"job_id": job["id"], "company": job["company"], "title": job["title"], "url": url, "description": description},
                "pace": {"platform": platform(job), "seconds_until_submission_allowed": seconds_until_open(self.w, job)},
                "account": {"username": account.get("account", ""), "sign_in_site": account.get("account_origin", ""),
                            "has_password": account.get("has_password", False), "status": accounts.status(job)},
                "applicant": job_profile(profile, job, previous)}
