"""Profile, documents, tracker and background tasks; the agent works through the MCP helper and never through ApplyDesk's browser."""

import base64
import threading
from pathlib import Path

from .discovery import public_job_url
from .document_deletion import DocumentDeletion
from .documents import DocumentService, is_pdf_upload
from .employer_accounts import EmployerAccounts
from .job_saving import find_duplicate
from .local_secrets import LocalSecrets
from .mailbox import Mailbox
from .profile import profile_with_defaults, validate_profile, with_roles
from .agent_engine import AgentEngine
from .resumes import ResumeLibrary
from .storage import Store
from .upload_staging import UploadStaging
from .writing_style import read_style

PROFILE_CHANGED = "Your profile changed after this form was filled. Check its answers."


def _without_text(record):
    """A file's record for the window, which asks every few seconds and reads a file's text only in its preview."""
    return {key: value for key, value in record.items() if key not in ("text", "blocks", "letter_text")}


class Workspace:
    """Share local storage and bounded background work across HTTP requests."""

    def __init__(self, root, secrets=None):
        self.root = Path(root)
        self.store = Store(self.root)
        self.secrets = secrets or LocalSecrets(self.root)
        self.docs = DocumentService(self.root / "documents")
        self.staging = UploadStaging(self.root)  # Built before the agent engine, whose run recovery clears it.
        self.tasks = {}
        self.lock = threading.RLock()
        self.resumes = ResumeLibrary(self)
        self.mailbox = Mailbox(self)
        self.agent = AgentEngine(self)  # Also ends a run the previous launch left open.

    def profile(self):
        """Return the canonical profile or a blank onboarding draft."""
        return with_roles(profile_with_defaults(self.store.get("profile", "main", {})), self.resumes.roles())

    def state(self):
        """Expose UI state while keeping secrets private."""
        # Tasks are read first: reading the open run waits for a running import, and a task shown as finished
        # must come with the resume or transcript it added.
        tasks = [dict(task) for task in list(self.tasks.values())]
        accounts = EmployerAccounts(self)
        return {"profile": self.profile(),
                "jobs": [accounts.display(job) for job in self.store.all("job") if not job.get("removed_at")],
                "employer_accounts": accounts.listing(),
                "mailbox": self.mailbox.status(), "has_writing_style": bool(read_style(self)),
                "documents": [_without_text(record) for record in self.docs.manifest.values() if record["kind"] in {"document", "resume"}],
                "uploads": [{key: record.get(key) for key in ("id", "kind", "filename", "title")}
                            for record in self.docs.manifest.values() if record["kind"] != "document"],
                "resumes": [_without_text(record) for record in self.resumes.list()],
                "run_open": bool(self.agent.runs.open_run()),
                "tasks": [{**task, "result": _without_text(task["result"])} if "result" in task else task for task in tasks]}

    def save_profile(self, data):
        """Save confirmed facts; forms already filled with the earlier answers need the user's check."""
        if isinstance(data, dict):
            data = {**data, "industries": self.resumes.roles()}  # Roles are edited on each resume, never here.
        transcripts = {key for key, record in self.docs.manifest.items() if record["kind"] == "transcript" and is_pdf_upload(record)}
        self.store.put("profile", "main", validate_profile(data, self.profile(), transcripts))
        self.flag_filled_forms()
        return self.profile()

    def flag_filled_forms(self, message=PROFILE_CHANGED):
        """Move filled forms to Needs input; other rows read the current profile when the agent next begins them."""
        for job in self.store.all("job"):
            if job["status"] == "manual_review" and not job.get("removed_at"):
                self.store.job(job["id"], status="needs_review", exceptions=[message], event=message)

    def add_job(self, data):
        """Accept only a user-supplied public job URL and avoid duplicate rows; the company makes the row count in answers."""
        url = public_job_url(str(data.get("url", "")).strip())
        company, title = (str(data.get(key) or "").strip()[:500] for key in ("company", "title"))
        # The same listing under another spelling of its link (tracking, a trailing slash) is the same row, removed or not.
        existing = find_duplicate(self.store, url)
        if not existing:
            return self.store.add_job(url, company, title)
        # The user can correct what they typed; a name from a saved listing or a linked account stays.
        settled = existing.get("company") and any(existing.get(key) for key in ("public_source", "recommendation_source", "employer_account_id"))
        changes = {"company": company, "title": title or existing["title"]} if company and not settled else {}
        if existing.get("removed_at"):
            changes["removed_at"] = None
            # A skipped application left the tracker; brought back, it shows as Not started.
            if existing["status"] == "skipped":
                changes["status"] = "new"
        return self.store.job(existing["id"], **changes) if changes else existing

    def task_running(self):
        """Whether a file import is still working."""
        return any(task["status"] == "running" for task in self.tasks.values())

    def remove_jobs(self, data):
        """Hide selected applications; refused while a task runs or the agent is applying to a job."""
        with self.lock:
            if self.task_running():
                raise ValueError("Another task is running. Wait for it to finish first.")
            self.agent.runs.require_idle()
            ids = self.store.remove_jobs(data.get("ids"))
        return {"removed": len(ids)}

    def import_file(self, data):
        """Keep an uploaded resume, or attach a transcript at once for a saved school. Draft schools link it on profile save."""
        if data.get("kind") not in ("transcript", "resume"):
            raise ValueError("Unknown document import kind.")
        try:
            content = base64.b64decode(data["data"], validate=True)
        except (ValueError, KeyError):
            raise ValueError("Invalid file upload.") from None
        # Serialize with document deletion and agent edits so a slow import cannot restore old facts.
        with self.lock:
            if data["kind"] == "resume":
                return self._import_resume(data["filename"], content, data.get("replace"))
            profile = self.profile()
            targets = self._transcript_targets(profile, data.get("school_id"))
            record = self.docs.import_file(data["filename"], content, "transcript")
            if not targets:
                return record
            for target in targets:
                target["transcript_id"] = record["id"]
            profile["revision"] += 1
            try:
                self.store.put("profile", "main", profile)
            except Exception:
                self.docs.remove_upload(record["id"])
                raise
            self.flag_filled_forms("Your transcript changed after this form was filled. Check its attachment.")
            return record

    @staticmethod
    def _transcript_targets(profile, school):
        """The saved school's degrees that take this transcript; a blank school keeps the upload for a school not saved yet."""
        if not school:
            return []
        targets = [row for row in profile["education"] if row["school_id"] == school]
        if not targets:
            raise ValueError("Choose a saved school for this transcript.")
        return targets

    def _import_resume(self, filename, content, replaced):
        """Add a resume to the library, or put it in the place of the one the user is replacing."""
        if replaced is not None:
            self.agent.runs.require_idle()  # The job in progress may still attach the file being replaced.
        try:
            record = self.docs.import_file(filename, content, "resume")
        except ValueError:
            raise
        except Exception:
            # A renderer's own words can name files in the data folder, and a task's error is shown in the window.
            raise ValueError("Cannot read or preview this resume. Upload a readable PDF.") from None
        try:
            if replaced is None:
                self.resumes.add(record["id"])
            else:
                self.resumes.replace(replaced, record["id"])
        except Exception:
            self.docs.remove_upload(record["id"])
            raise
        if replaced is None:
            return record
        try:
            run = self.agent.runs.open_run()
            if run and replaced in run["resume_hashes"]:  # The open run carries on with the file put in the earlier one's place.
                del run["resume_hashes"][replaced]
                run["resume_hashes"][record["id"]] = record["source_sha256"]
                self.agent.runs.save(run)
            self.flag_filled_forms("Your resume changed after this form was filled. Check the attached resume.")
        finally:
            DocumentDeletion(self).discard_replaced(replaced)  # Also when a step above failed: the library no longer lists it.
        return record

    def start_import(self, data):
        """Schedule one upload at a time and expose its progress to the window."""
        with self.lock:
            if self.task_running():
                raise ValueError("Another task is running. Wait for it to finish first.")
            task = {"id": "import", "status": "running", "message": "Working…"}
            self.tasks["import"] = task
        threading.Thread(target=self._run_import, args=(task, data), daemon=True).start()
        return {"task": "import"}

    def _run_import(self, task, data):
        """Publish the imported file or its error without storing the request payload."""
        try:
            task.update(status="done", message="Finished", result=self.import_file(data))
        except Exception as exc:
            task.update(status="error", message=str(exc))

    def close(self):
        """Let the Mac sleep again and close the database without changing application statuses."""
        self.agent.close()
        self.store.close()
