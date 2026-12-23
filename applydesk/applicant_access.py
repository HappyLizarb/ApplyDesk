"""Secrets released only for the job in progress: employer sign-ins, emailed sign-in codes and the disciplinary answer."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .account_scope import employer_key, https_origin
from .agent_contract import object_fields, string
from .applicant_answers import disciplinary_answer
from .employer_accounts import EmployerAccounts
from .tool_catalog import ACCOUNT_ACTIONS

AFTER_SUBMIT = "A code requested after Submit confirms that a person is applying. Ask the user to enter it."


class ApplicantAccess:
    """Hand the agent one secret at a time, scoped to the open run's current job."""

    def __init__(self, runs):
        self.runs, self.w = runs, runs.w
        self.used_codes = {}  # Job ID -> when its last released code arrived; the code itself is never kept.

    def account(self, session_id, data):
        """Return this employer's username and password for the sign-in, signup or reset page the agent is on."""
        object_fields(data, ["run_id", "job_id", "sign_in_url", "action", "max_length"])
        with self.runs.lock:
            _, job = self.runs.jobs.in_progress(session_id, data)
        action, url = data["action"], string(data["sign_in_url"], 2000)
        if action not in ACCOUNT_ACTIONS:
            raise ValueError("Use action sign_in, create_account or reset_password.")
        origin = https_origin(url)
        accounts = EmployerAccounts(self.w)
        if action == "reset_password":
            username, password = accounts.reset_password(job, origin, data["max_length"])
        else:
            username, password = accounts.credentials(job, origin, self._realm(job, origin), action, data["max_length"])
        return {"username": username, "password": password, "sign_in_site": origin}

    def sign_in_code(self, session_id, data):
        """Return the newest emailed code for the saved account on the sign-in page the agent is on."""
        object_fields(data, ["run_id", "job_id", "sign_in_url"])
        with self.runs.lock:
            run, job = self._before_submit(session_id, data)
        origin, started = https_origin(string(data["sign_in_url"], 2000)), run["job_started_at"]
        account = self.w.store.get("employer_account", employer_key(job))
        if not account or account["origin"] != origin:
            raise ValueError("No account is saved for this employer on this site, so its codes stay with the user. Ask them.")
        if max(account.get("attempted_at") or "", account.get("reset_at") or "") >= started:
            raise ValueError("This account was created, or its password changed, during this job. "
                             "Its codes may confirm that, so ask the user to enter them.")
        if any(item["job_id"] == job["id"] and item["started_at"] >= started for item in self.w.store.all("unissued_submission")):
            raise ValueError(AFTER_SUBMIT)
        since = max(datetime.fromisoformat(started), self.used_codes.get(job["id"], datetime.min.replace(tzinfo=timezone.utc)))
        found = self.w.mailbox.sign_in_code(job["company"], urlsplit(origin).hostname, since)
        with self.runs.lock:  # The user may have quit, or ended the job, during the lookup.
            self.w.agent.check_active()
            self._before_submit(session_id, data)
            # Mail times have whole seconds; a code that was already used is never returned again.
            self.used_codes[job["id"]] = datetime.fromisoformat(found["received_at"]) + timedelta(seconds=1)
            self.w.store.event(job["id"], f"Your agent used a sign-in code emailed by {found['sender']}.")
        return found

    def _before_submit(self, session_id, data):
        """The job in progress, refused once its Submit click was reserved."""
        run, job = self.runs.jobs.in_progress(session_id, data)
        if job["status"] == "submitting":
            raise ValueError(AFTER_SUBMIT)
        return run, job

    def discipline(self, session_id, data):
        """Return the saved disciplinary answer for the exact form question that asks for it."""
        object_fields(data, ["run_id", "job_id", "question"])
        with self.runs.lock:
            self.runs.jobs.in_progress(session_id, data)
        return disciplinary_answer(self.w.profile(), string(data["question"], 2000))

    def _realm(self, job, origin):
        """Scope accounts by HTTPS site; an older account's narrower sign-in page on that site still applies."""
        saved = self.w.store.get("employer_account", employer_key(job)) or {}
        realm = saved.get("realm")
        return realm if realm and https_origin(realm) == origin else origin
