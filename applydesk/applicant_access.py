"""Employer account and verification actions scoped to one job in progress."""

import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .account_attempts import LoginUnavailable, account_status, note_issued, record_outcome
from .account_scope import employer_key, https_origin
from .agent_contract import string
from .applicant_answers import disciplinary_answer
from .employer_accounts import EmployerAccounts
from .lifecycle import open_employer_link
from .mailbox import MAIL_LIFETIME
from .public_source import listing
from .sign_in_links import AUTHORITY
from .tool_catalog import ACCOUNT_ACTIONS, ACCOUNT_OUTCOMES, LINK_PURPOSES

ACCOUNT_RESERVED = "A submission is reserved. Resolve its outcome before any account actions."


class ApplicantAccess:
    """Hand the agent one secret at a time, scoped to the job in progress that the call names."""

    def __init__(self, runs):
        self.runs, self.w = runs, runs.w
        self.used_codes = {}  # Job ID -> when its last released code arrived; the code itself is never kept.
        self.used_links = {}  # Only fingerprints and expiry times, including uncertain Chrome handoffs.

    def account(self, session_id, data):
        """Issue credentials for this job, or give the agent a clear next step when no login is available."""
        action, url = data["action"], string(data["sign_in_url"], 2000)
        if action not in ACCOUNT_ACTIONS:
            raise ValueError("Use action sign_in, create_account or reset_password.")
        origin = https_origin(url)
        accounts = EmployerAccounts(self.w)
        with self.runs.lock, self.w.store.lock:
            run, job = self.runs.jobs.in_progress(session_id, data, reserved_error=ACCOUNT_RESERVED)
            try:
                if action == "reset_password":
                    username, password = accounts.reset_password(job, origin, data["max_length"])
                else:
                    username, password = accounts.credentials(job, origin, self._realm(job, origin), action, data["max_length"])
            except LoginUnavailable as exc:
                return {"status": exc.status, "sign_in_site": origin, "next": str(exc)}
            status = note_issued(self.w.store, run, job, action)
            return {"username": username, "password": password, "sign_in_site": origin, "status": status}

    def record_account_outcome(self, session_id, data):
        """Only this visit to the job may report the result of a password issued for its site."""
        action, outcome = data["action"], data["outcome"]
        if action not in ACCOUNT_ACTIONS or outcome not in ACCOUNT_OUTCOMES:
            raise ValueError("Choose a supported account action and outcome.")
        origin = https_origin(string(data["sign_in_url"], 2000))
        with self.runs.lock, self.w.store.lock:
            run, job = self.runs.jobs.in_progress(session_id, data, reserved_error=ACCOUNT_RESERVED)
            return record_outcome(self.w, run, job, origin, action, outcome)

    def sign_in_code(self, session_id, data):
        """Return the newest code the site the agent is on emailed for this employer, whatever the code is for.

        The user decided that the agent enters every emailed code: sign-in, a new account, a password reset they
        approved, or a check after Submit. The mail must still come from that site and be about this employer.
        """
        with self.runs.lock:
            run, job = self.runs.jobs.in_progress(session_id, data)
        origin, started = https_origin(string(data["sign_in_url"], 2000)), run["in_progress"][job["id"]]["started_at"]
        since = max(datetime.fromisoformat(started), self.used_codes.get(job["id"], datetime.min.replace(tzinfo=timezone.utc)))
        found = self.w.mailbox.sign_in_code(job["company"], urlsplit(origin).hostname, since)
        with self.runs.lock, self.w.store.lock:  # The user may have quit, or the job may have ended, during the lookup.
            self.w.agent.check_active()
            self.runs.jobs.in_progress(session_id, data)
            # Mail times have whole seconds; a code that was already used is never returned again.
            self.used_codes[job["id"]] = datetime.fromisoformat(found["received_at"]) + timedelta(seconds=1)
            self.w.store.job(job["id"], event=f"Your agent used a sign-in code emailed by {found['sender']}.")
        return found

    def _link_origin(self, job, data):
        """A caller's page alone cannot authorize a destination for an emailed login."""
        page = string(data["sign_in_url"], 2000)
        if (data["purpose"] not in LINK_PURPOSES or "?" in page or "#" in page or "\\" in page
                or not AUTHORITY.fullmatch(urlsplit(page).netloc)):
            raise ValueError("Use the requesting HTTPS page without tokens, query or fragment and a supported purpose.")
        origin = https_origin(page)
        account = self.w.store.get("employer_account", employer_key(job))
        if account and account.get("reset_key"):
            raise ValueError("Ask the user to finish account recovery manually.")
        if account_status(account) == "confirmed" and account["origin"] == origin:
            return origin
        if https_origin(listing(job)[0]) != origin:
            raise ValueError("This site does not match the listing or confirmed employer login. Ask the user to continue.")
        return origin

    def open_sign_in_link(self, session_id, data):
        """Check the job and mailbox again after Gmail answers, then send the URL only to Chrome."""
        mailbox = self.w.mailbox
        with self.runs.lock:
            run, job = self.runs.jobs.in_progress(session_id, data)
            entry = run["in_progress"][job["id"]]
            origin = self._link_origin(job, data)
            generation = mailbox.changes
        since = datetime.fromisoformat(entry["started_at"])
        received, link = mailbox.sign_in_link(job["company"], origin, since, data["purpose"])
        with self.runs.lock, mailbox.lock, self.w.store.lock:
            self.w.agent.check_active()
            run, current = self.runs.jobs.in_progress(session_id, data)
            if (run["in_progress"][job["id"]] is not entry or current["company"] != job["company"]
                    or generation != mailbox.changes or self._link_origin(current, data) != origin):
                raise ValueError("The application or mailbox changed. Ask the user to continue.")
            now = datetime.now(timezone.utc)
            self.used_links = {key: end for key, end in self.used_links.items() if end > now}
            fingerprint = hashlib.sha256(link.encode()).digest()
            if fingerprint in self.used_links or not now - MAIL_LIFETIME <= received <= now:
                raise ValueError("This link is unavailable or already handled. Check the open tab with the user.")
            self.used_links[fingerprint] = now + MAIL_LIFETIME
            open_employer_link(link)
        return {"status": "opened", "purpose": data["purpose"]}

    def discipline(self, session_id, data):
        """Return the saved disciplinary answer for the exact form question that asks for it."""
        with self.runs.lock:
            self.runs.jobs.in_progress(session_id, data)
        return disciplinary_answer(self.w.profile(), string(data["question"], 2000))

    def _realm(self, job, origin):
        """Scope accounts by HTTPS site; an older account's narrower sign-in page on that site still applies."""
        saved = self.w.store.get("employer_account", employer_key(job)) or {}
        realm = saved.get("realm")
        return realm if realm and https_origin(realm) == origin else origin
