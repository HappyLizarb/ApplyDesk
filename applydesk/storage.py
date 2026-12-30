"""Small transactional store; secrets belong in LocalSecrets, never in these records."""

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .job_details import parse_job_details


def now():
    """Return a sortable UTC timestamp for local history."""
    return datetime.now(timezone.utc).isoformat()


def _logged(job, message, at=None):
    """The job's log with one more entry; only the newest hundred are kept."""
    return (job.get("history", []) + [{"at": at or now(), "message": message}])[-100:]


def filled_form(job):
    """A form the agent filled that still waits for the user; one the user marked Submitted has been sent as it was."""
    return job["status"] == "manual_review" and not job.get("removed_at") and job.get("manual_status") != "submitted"


class Store:
    """Persist profile, settings, and job records without an ORM."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.root / "workspace.sqlite", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))")
        self.db.commit()

    def get(self, kind, record_id, default=None):
        """Load a detached JSON value so callers cannot mutate stored records accidentally."""
        with self.lock:
            row = self.db.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, record_id)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, kind, record_id, value):
        """Commit a complete record atomically."""
        if kind == "job":
            # The description the agent captured comes first; a row imported from a job platform falls back on that posting.
            source_text = (value.get("recommendation_source") or {}).get("description")
            captured = value.get("details_origin") == "captured"
            description = value.get("details", "") if captured else source_text or value.get("details", "")
            origin = "captured" if captured else "source" if source_text else "unknown"
            value = {**value, "details_origin": origin, **parse_job_details(description)}
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (kind, record_id, json.dumps(value)))
        return value

    def all(self, kind):
        """Return records in creation order for the spreadsheet."""
        with self.lock:
            rows = self.db.execute("SELECT data FROM records WHERE kind=? ORDER BY rowid", (kind,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def delete(self, kind, record_id):
        """Remove one identified record without discarding unrelated cached results."""
        with self.lock, self.db:
            self.db.execute("DELETE FROM records WHERE kind=? AND id=?", (kind, record_id))

    def job(self, record_id, *, event=None, **changes):
        """Save a job change and its optional progress message in the same write."""
        with self.lock:
            job = self.get("job", record_id)
            if not job:
                raise ValueError("Application not found.")
            stamp = now()
            if event is not None:
                job.update(history=_logged(job, event, stamp), progress=event)
            job.update(changes, updated_at=stamp)
            return self.put("job", record_id, job)

    def set_board_status(self, data):
        """Record a manual tracker edit without changing the employer receipt or submission attempt."""
        labels = {"new": "Not started", "needs_review": "Needs input", "submitted": "Submitted"}
        if set(data) != {"id", "status", "previous"} or not all(isinstance(value, str) for value in data.values()) or data["status"] not in labels:
            raise ValueError("Choose an available application status.")
        with self.lock:
            job = self.get("job", data["id"])
            if not job or job.get("removed_at"):
                raise ValueError("This application is no longer on the board.")
            if job["status"] in {"preparing", "submitting"} or any(
                    run.get("status") == "running" and job["id"] in (run.get("in_progress") or {}) for run in self.all("application_run")):
                raise ValueError("This application is in progress. Change its status when the agent finishes.")
            current = job.get("manual_status") or job["status"]
            if current != data["previous"] and current != data["status"]:
                raise ValueError("The application status changed. Refresh the row and try again.")
            if job.get("manual_status") != data["status"]:
                self.job(job["id"], manual_status=data["status"], history=_logged(job, "Manually marked " + labels[data["status"]] + "."))
            return {"id": job["id"], "manual_status": data["status"]}

    def begin_preparation(self, job_id, *, resume_id=None):
        """Check the latest tracker decision and claim the row with the selected resume in one write."""
        with self.lock:
            job = self.get("job", job_id)
            if not job or job.get("removed_at") or job["status"] == "submitted":
                raise ValueError("Choose an application that has not been removed or submitted.")
            if job.get("manual_status") == "submitted":
                raise ValueError("This application has been manually marked Submitted.")
            selection = {"resume_id": resume_id, "event": "Your agent started this application."} if resume_id else {}
            return self.job(job_id, status="preparing", exceptions=[], manual_status=None, **selection)

    def remove_jobs(self, ids):
        """Retain selected records as import exclusions in one atomic transaction."""
        if not isinstance(ids, list) or not ids or any(not isinstance(value, str) or not value for value in ids):
            raise ValueError("Select at least one application.")
        ids = list(dict.fromkeys(ids))
        with self.lock, self.db:
            jobs = [self.get("job", record_id) for record_id in ids]
            if any(job is None for job in jobs):
                raise ValueError("Application not found. Refresh the list and try again.")
            timestamp = now()
            records = [(json.dumps({**job, "removed_at": job.get("removed_at") or timestamp}), job["id"])
                       for job in jobs]
            self.db.executemany("UPDATE records SET data=? WHERE kind='job' AND id=?", records)
        return ids

    def add_job(self, url, company="", title=""):
        """Create a job with explicit unknown document and application states."""
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "url": url, "company": company, "title": title or "New application",
               "details": "", "status": "new", "exceptions": [], "resume_id": None,
               "cover_id": None, "cover_state": "not_checked", "account": "",
               "created_at": now(), "updated_at": now(), "history": []}
        return self.put("job", job_id, job)

    def release_unissued(self, job_id, key, permit, message):
        """Return the slot when the employer's form visibly refused the click; the refusal stays on record."""
        with self.lock, self.db:
            attempt, job = self.get("submission_attempt", key), self.get("job", job_id)
            if (not attempt or attempt["id"] != permit or attempt["status"] != "submitting"
                    or attempt["job_id"] != job_id or job["status"] != "submitting"):
                raise ValueError("The reserved application changed. Check the existing attempt.")
            stamp = now()
            attempt.update(status="not_sent", finished_at=stamp, reason=message)
            job.update(status="needs_review", exceptions=[message], progress=message, updated_at=stamp, history=_logged(job, message, stamp))
            self.db.execute("UPDATE records SET data=? WHERE kind='job' AND id=?", (json.dumps(job), job_id))
            self.db.execute("INSERT INTO records VALUES ('unissued_submission',?,?)", (permit, json.dumps(attempt)))
            self.db.execute("DELETE FROM records WHERE kind='submission_attempt' AND id=?", (key,))

    def close(self):
        """Flush local state during a clean app shutdown."""
        self.db.close()
