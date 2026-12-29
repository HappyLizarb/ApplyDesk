"""Track what the agent actually requested separately from what the employer accepted."""

from .account_scope import employer_key
from .storage import now


class LoginUnavailable(ValueError):
    """A missing or unusable local login needs a next step, never an invented credential."""

    def __init__(self, status):
        """Only a truly missing account can lead to registration."""
        self.status = status
        if status == "missing":
            message = ("No login is saved. Continue as a guest if offered. Only use create_account if the site requires "
                       "an account and does not report an existing one.")
        elif status == "pending_reset":
            message = "Ask the user to check the reset result and save the working password in Accounts before continuing."
        else:
            message = ("Do not create another account. Ask the user to sign in or correct the saved login. "
                       "Ask before starting account recovery.")
        super().__init__(message)


def account_status(record):
    """What the agent may do with a saved account; a stored password alone never means that signup succeeded."""
    if not record:
        return "missing"
    if record.get("reset_key"):
        return "pending_reset"
    if record.get("status") == "rejected":
        return "rejected"
    if not record.get("has_password"):
        return "incomplete"
    if record.get("status") == "creation_attempted":
        return "pending_signup"
    return "confirmed" if record.get("status") == "confirmed" else "saved"


def action_scope(run, job, action):
    """Resuming a job starts a new visit, even for the same job and agent session."""
    return {"run_id": run["id"], "job_id": job["id"], "started_at": run["in_progress"][job["id"]]["started_at"], "action": action}


def note_issued(store, run, job, action):
    """Bind an issued action to this visit to the job, without storing the password or page URL."""
    record = store.get("employer_account", employer_key(job))
    record["issued"] = action_scope(run, job, action)
    store.put("employer_account", record["id"], record)
    return account_status(record)


def record_outcome(workspace, run, job, origin, action, outcome):
    """Consume only a matching credential request, while the caller holds the run and store locks."""
    record = workspace.store.get("employer_account", employer_key(job))
    if not record or record["origin"] != origin or record.get("issued") != action_scope(run, job, action):
        raise ValueError("No matching account action was issued for this job and sign-in site.")
    del record["issued"]
    obsolete = None
    if outcome != "unknown":
        obsolete = _resolve(record, action, outcome, workspace.secrets)
    workspace.store.put("employer_account", record["id"], record)
    if obsolete:
        workspace.secrets.delete(obsolete)
    return {"status": account_status(record), "action": action, "outcome": outcome}


def _resolve(record, action, outcome, secrets):
    """Swap secret references on confirmed reset only. Retire a rejected signup without allowing a second one."""
    if action == "reset_password":
        replacement = record.pop("reset_key")
        if outcome == "rejected":
            return replacement
        if not secrets.get(replacement):
            raise ValueError("The pending password is unavailable. Ask the user to update the saved login.")
        previous = record["secret_key"]
        # The new time changes the Accounts page's list, which is what makes the page read the password again.
        record.update(secret_key=replacement, has_password=True, status="confirmed", reset_at=now())
        return previous
    record["status"] = outcome
    if action == "create_account" and outcome == "rejected":
        record["has_password"] = False
        return record["secret_key"]
    return None
