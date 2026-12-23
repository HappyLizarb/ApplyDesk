"""Profile, documents, tracker and background tasks; the agent works through the MCP helper and never through ApplyDesk's browser."""

import base64
import threading
from pathlib import Path

from .documents import DocumentService
from .employer_accounts import EmployerAccounts
from .keychain import Keychain
from .local_secrets import LocalSecrets
from .mailbox import Mailbox
from .profile import PROFILE_SCHEMA_VERSION, empty_profile, profile_with_defaults, public_job_url, validate_profile, with_roles
from .agent_engine import AgentEngine
from .resumes import ResumeLibrary
from .storage import Store
from .writing_style import read_style

PROFILE_CHANGED = "Your profile changed after this form was filled. Check its answers."

class Workspace:
    """Share local storage and bounded background work across HTTP requests."""

    def __init__(self, root, secrets=None):
        self.root = Path(root)
        self.store = Store(self.root)
        self.secrets = secrets or LocalSecrets(self.root, Keychain())
        self.docs = DocumentService(self.root / "documents")
        self.tasks = {}
        self.lock = threading.RLock()
        self.resumes = ResumeLibrary(self)
        self.mailbox = Mailbox(self)
        self.agent = AgentEngine(self)  # Also ends a run the previous launch left open.

    def profile(self):
        """Return the canonical profile or a blank onboarding draft."""
        return with_roles(profile_with_defaults(self.store.get("profile", "main", empty_profile())), self.resumes.roles())

    def state(self):
        """Expose UI state while keeping secrets private."""
        accounts = EmployerAccounts(self)
        return {"profile": self.profile(), "profile_schema": PROFILE_SCHEMA_VERSION,
                "jobs": [accounts.display(job) for job in self.store.all("job") if not job.get("removed_at")],
                "employer_accounts": accounts.listing(),
                "mailbox": self.mailbox.status(), "has_writing_style": bool(read_style(self)),
                "documents": self.docs.list_documents(),
                "uploads": [{key: record.get(key) for key in ("id", "kind", "filename", "title")}
                            for record in self.docs.manifest.copy().values() if record["kind"] != "document"],
                "resumes": self.resumes.list(),
                "run_open": bool(self.agent.runs.open_run()), "tasks": list(self.tasks.values())}

    def save_profile(self, data):
        """Save confirmed facts; forms already filled with the earlier answers need the user's check."""
        if isinstance(data, dict):
            data = {**data, "industries": self.resumes.roles()}  # Roles are edited on each resume, never here.
        self.store.put("profile", "main", validate_profile(data, self.profile()))
        self.flag_filled_forms()
        return self.profile()

    def flag_filled_forms(self, message=PROFILE_CHANGED):
        """Move filled forms to Needs input; other rows read the current profile when the agent next begins them."""
        for job in self.store.all("job"):
            if job["status"] == "manual_review" and not job.get("removed_at"):
                self.store.job(job["id"], status="needs_review", exceptions=[message])
                self.store.event(job["id"], message)

    def add_job(self, data):
        """Accept only a user-supplied public job URL and avoid duplicate rows; the company makes the row count in answers."""
        url = public_job_url(str(data.get("url", "")).strip())
        company, title = (str(data.get(key) or "").strip()[:500] for key in ("company", "title"))
        existing = next((job for job in self.store.all("job") if job["url"] == url), None)
        if not existing:
            return self.store.add_job(url, company, title)
        # The user can correct what they typed; a name from a saved listing or a linked account stays.
        settled = existing.get("company") and any(existing.get(key) for key in ("public_source", "recommendation_source", "employer_account_id"))
        changes = {"company": company, "title": title or existing["title"]} if company and not settled else {}
        if existing.get("removed_at"):
            changes["removed_at"] = None
        return self.store.job(existing["id"], **changes) if changes else existing

    def task_running(self):
        """Whether a file import or the resume picker is still working."""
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
        """Decode a bounded transcript upload and keep its identity in the profile; resumes come from the file picker."""
        if data.get("kind") != "transcript":
            raise ValueError("Unknown document import kind.")
        try:
            content = base64.b64decode(data["data"], validate=True)
        except (ValueError, KeyError):
            raise ValueError("Invalid file upload.") from None
        record = self.docs.import_file(data["filename"], content, "transcript")
        profile = self.profile()
        profile["transcript_id"] = record["id"]
        profile["revision"] += 1
        self.store.put("profile", "main", profile)
        self.flag_filled_forms("Your transcript changed after this form was filled. Check its attachment.")
        return record

    def import_local_resume(self, path):
        """Register the selected original and add its verified document ID to the resume library."""
        record = self.docs.register_resume(path)
        try:
            self.resumes.add(record["id"])
        except Exception:
            self.docs.remove_upload(record["id"])
            raise
        return record

    def start(self, name, action, *args):
        """Run one bounded background task at a time with visible progress and errors."""
        with self.lock:
            if self.task_running():
                raise ValueError("Another task is running. Wait for it to finish first.")
            self.tasks[name] = {"id": name, "status": "running", "message": "Working…"}
        threading.Thread(target=self._run, args=(name, action, args), daemon=True).start()
        return {"task": name}

    def _run(self, name, action, args):
        """Keep exceptions visible without returning private request payloads or traces."""
        try:
            result = action(*args)
            self.tasks[name].update(status="done", message="Finished", result=result)
        except Exception as exc:
            self.tasks[name].update(status="error", message=str(exc))

    def close(self):
        """Let the Mac sleep again and close the database without changing application statuses."""
        self.agent.close()
        self.store.close()
