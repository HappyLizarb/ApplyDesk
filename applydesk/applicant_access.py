"""Employer account and verification actions scoped to one job in progress."""

import re
from datetime import datetime

from .account_attempts import LoginUnavailable, note_issued, record_outcome
from .account_scope import employer_key, https_origin
from .agent_contract import string
from .applicant_answers import disciplinary_answer
from .employer_accounts import EmployerAccounts
from .sign_in_mail import sender_domain
from .tool_catalog import ACCOUNT_ACTIONS, ACCOUNT_OUTCOMES

ACCOUNT_RESERVED = "A submission is reserved. Resolve its outcome before any account actions."
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")  # A name fit for the job's history.


def _history_line(messages):
    """What the job's history keeps of a lookup: how many messages the agent was shown and their senders' domains."""
    if not messages:
        return "Your agent looked for new email and found none."
    domains = {sender_domain(message.get("from", {}).get("address", "")) for message in messages}
    named = sorted(domain for domain in domains if DOMAIN.fullmatch(domain))
    senders = ", ".join(named + ["an unknown sender"] * (len(named) < len(domains)))
    return f"Your agent was shown {len(messages)} new email{'' if len(messages) == 1 else 's'}, sent from {senders}."


class ApplicantAccess:
    """Hand the agent a login or the newly arrived mail, scoped to the job in progress that the call names."""

    def __init__(self, runs):
        self.runs, self.w = runs, runs.w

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

    def recent_mail(self, session_id, data):
        """Hand the agent the mail that arrived during this visit to the job, at most ten minutes back.

        The user decided that the agent reads these emails and picks out the code or link itself, instead of
        ApplyDesk matching senders and wording. So every sender and folder is listed, unrelated mail included.
        What stays here: the job must be in progress in this agent session before and after the lookup, no older
        mail is read, and only the senders' domains are kept, in the job's history.
        """
        with self.runs.lock:
            run, job = self.runs.jobs.in_progress(session_id, data)
            visit = run["in_progress"][job["id"]]
        found = self.w.mailbox.recent_mail(datetime.fromisoformat(visit["started_at"]))
        with self.runs.lock, self.w.store.lock:  # The user may have quit, or the job may have ended, during the lookup.
            self.w.agent.check_active()
            run, _ = self.runs.jobs.in_progress(session_id, data)
            if run["in_progress"][job["id"]] is not visit:
                raise ValueError("This job was started again during the lookup. Call recent_mail again.")
            self.w.store.job(job["id"], event=_history_line(found["messages"]))
        return found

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
