"""One durable applicant account per known employer, shared across its roles."""

import secrets
import uuid
from urllib.parse import urlsplit

from .account_attempts import LoginUnavailable, account_status
from .account_scope import employer_key, https_origin
from .agent_contract import object_fields
from .storage import now

MIN_PASSWORD = 12  # Shortest generated password: eight random characters plus one of each required class.


def new_password(max_length=None):
    """A random password within the site's stated length limit, with upper, lower, digit and symbol."""
    if max_length is not None and (type(max_length) is not int or max_length < MIN_PASSWORD):
        raise ValueError(f"Password limits under {MIN_PASSWORD} characters are unsupported. Ask the user to set this password.")
    random = secrets.token_urlsafe(24)
    return (random if max_length is None else random[:max_length - 4]) + "Aa1!"


def _account_name(value):
    """Apply the same username rules to the job dialog and Accounts page."""
    account = value.strip()
    if not account or len(account) > 500:
        raise ValueError("Enter the employer account email or username.")
    return account


class EmployerAccounts:
    """Serialize account reservations; passwords stay solely in the workspace's secret store."""

    def __init__(self, workspace):
        self.w = workspace
        self.store = workspace.store

    def _job(self, job):
        """Always use stored identity rather than a stale caller-supplied company name."""
        current = self.store.get("job", job["id"])
        if not current:
            raise ValueError("Application not found.")
        key = employer_key(current)
        if current.get("employer_account_id") not in {None, key}:
            raise ValueError("This application's employer changed. Review its account manually.")
        return current, key

    def _related(self, key):
        """Include removed applications so deleting a row never forgets a previous signup."""
        jobs = []
        for job in self.store.all("job"):
            try:
                if employer_key(job) == key:
                    jobs.append(job)
            except ValueError:
                continue
        return jobs

    def _new(self, job, key, account, origin, status):
        """Random secret identifiers remain unique across separate local workspaces."""
        return {"id": key, "company": job["company"], "account": account, "origin": origin,
                "secret_key": "employer-account:" + uuid.uuid4().hex, "status": status,
                "claimed_origins": [origin], "created_at": now()}

    def credentials(self, job, origin, realm, action, max_length=None):
        """Reserve before any external write, and never retry an existing or uncertain signup; every role shares the account."""
        with self.store.lock:
            job, key = self._job(job)
            record = self.store.get("employer_account", key)
            if record and action == "create_account":
                raise ValueError("An account or signup attempt already exists for this employer. "
                                 "Use Sign in or ask the user. Never create a second account.")
            if record:
                self._check_scope(record, origin, realm)
                if record.get("reset_key") or record.get("status") == "rejected":
                    raise LoginUnavailable(account_status(record))
                password = self.w.secrets.get(record["secret_key"])
            elif action == "create_account":
                record, password = self._reserve(job, key, origin, realm, max_length)
            else:
                raise LoginUnavailable("missing")
            if not password:
                record["has_password"] = False
                self.store.put("employer_account", key, record)
                raise LoginUnavailable(account_status(record))
            record.update(realm=realm, has_password=True)
            self.store.put("employer_account", key, record)
            self._attach(job, record)
            return record["account"], password

    def _check_scope(self, record, origin, realm):
        """A path is an extra boundary, not proof of a shared recruiting site's tenant."""
        if record["origin"] != origin or record.get("realm") not in {None, realm}:
            raise ValueError("The employer's sign-in website or account scope changed. Sign in manually.")
        if any(item["id"] != record["id"] and item.get("realm") == realm for item in self.store.all("employer_account")):
            raise ValueError("This sign-in page is shared by another employer identity. Sign in manually.")

    def _reserve(self, job, key, origin, realm, max_length=None):
        """A persisted reservation survives crashes, failed fills, and uncertain HTTP responses."""
        if any(item.get("realm") == realm or origin in {*item.get("claimed_origins", []), item.get("origin")}
               for item in self.store.all("employer_account")):
            raise ValueError("An employer account already uses this sign-in website. Verify the existing account manually.")
        account = self.w.profile()["identity"].get("email", "").strip()
        if not account:
            raise ValueError("Add your account email before creating an employer account.")
        password = new_password(max_length)
        record = self._new(job, key, account, origin, "creation_attempted")
        record.update(realm=realm, attempted_at=now())
        self.store.put("employer_account", key, record)
        self.w.secrets.set(record["secret_key"], password)
        return record, password

    def reset_password(self, job, origin, max_length=None):
        """Stage a new password separately until the employer visibly confirms the change."""
        with self.store.lock:
            job, key = self._job(job)
            record = self.store.get("employer_account", key)
            if not record:
                raise ValueError("No account is saved for this employer. Ask the user to sign in or save the existing account.")
            self._check_scope(record, origin, record.get("realm") or origin)
            if record.get("reset_key"):
                raise ValueError("A password reset is already pending. Ask the user to check the account before continuing.")
            password = new_password(max_length)
            reset_key = "employer-account:" + uuid.uuid4().hex
            self.w.secrets.set(reset_key, password)
            record.pop("issued", None)  # A delayed sign-in report cannot establish that the new password worked.
            record.update(reset_key=reset_key, reset_at=now())
            self.store.put("employer_account", key, record)
            self._attach(job, record)
            return record["account"], password

    def save(self, data):
        """Explicitly confirm one existing account for all roles at this employer."""
        url = str(data.get("account_origin", ""))
        parsed, origin = urlsplit(url), https_origin(url)
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("Enter the exact HTTPS sign-in origin, without a path, credentials, or query.")
        account = _account_name(str(data.get("account", "")))
        with self.store.lock:
            job, key = self._job(data)
            record = self.store.get("employer_account", key)
            if record and record["account"] != account:
                raise ValueError("This employer already has a different saved account. Reuse it or resolve the account manually.")
            if record and record["origin"] != origin and not data.get("password"):
                raise ValueError("Enter the password again when changing the sign-in origin.")
            record = record or self._new(job, key, account, origin, "saved")
            self._save_correction(record, data.get("password"), origin)
            return self.store.get("job", job["id"])

    def _save_correction(self, record, password, origin=None):
        """Invalidate outstanding reports and apply the user's manual correction to every related job."""
        record.pop("issued", None)
        obsolete = []  # Passwords that no record names once this correction is saved.
        if origin is not None:
            # A job dialog can change the origin. Reserve it before any secret write, even if that write fails.
            record["claimed_origins"] = sorted({*record.get("claimed_origins", []), record["origin"], origin})
            if record["origin"] != origin:
                record.pop("realm", None)
                obsolete.append(record["secret_key"])
                record.update(origin=origin, secret_key="employer-account:" + uuid.uuid4().hex, has_password=False)
            self.store.put("employer_account", record["id"], record)

        if password:
            self.w.secrets.set(record["secret_key"], str(password))
            record.update(has_password=True, status="saved")
            obsolete.append(record.pop("reset_key", None))
        elif origin is not None:
            record["has_password"] = bool(self.w.secrets.get(record["secret_key"]))
            obsolete.clear()  # Without a new password nothing was replaced.
        self.store.put("employer_account", record["id"], record)
        for key in filter(None, obsolete):
            self.w.secrets.delete(key)
        for job in self._related(record["id"]):
            self._attach(job, record)

    def listing(self):
        """Every saved employer account for the Accounts page, without its password."""
        rows = [{"id": record["id"], "company": record["company"], "account": record["account"], "origin": record["origin"],
                 "has_password": record.get("has_password", False), "changed_at": record.get("reset_at", "")}
                for record in self.store.all("employer_account")]
        return sorted(rows, key=lambda row: row["company"].casefold())

    def _saved(self, identity):
        """One saved account by its ID."""
        record = self.store.get("employer_account", identity) if isinstance(identity, str) else None
        if not record:
            raise ValueError("This employer account is no longer saved.")
        return record

    def reveal(self, data):
        """Return one password because the user asked to see or copy it."""
        object_fields(data, ["id"])
        with self.store.lock:
            password = self.w.secrets.get(self._saved(data["id"])["secret_key"])
        if not password:
            raise ValueError("No password is saved for this account.")
        return {"password": password}

    def update(self, data):
        """Correct the saved username or password; a blank password keeps the current one."""
        object_fields(data, ["id", "account", "password"])
        if not all(isinstance(value, str) for value in data.values()) or len(data["password"]) > 1000:
            raise ValueError("Enter the account and password as text.")
        account = _account_name(data["account"])
        self.w.agent.runs.require_idle()
        with self.store.lock:
            record = self._saved(data["id"])
            record["account"] = account
            self._save_correction(record, data["password"])
        return {"saved": True}

    def _attach(self, job, record):
        """Application rows reference the shared account without copying its secret."""
        return self.store.job(job["id"], employer_account_id=record["id"], account=record["account"],
                              account_origin=record["origin"], has_password=record.get("has_password", False))

    def display(self, job):
        """Show the same saved account on newly discovered roles without reading its password."""
        try:
            record = self.store.get("employer_account", employer_key(job))
        except ValueError:
            return job
        if not record:
            return job
        return {**job, "employer_account_id": record["id"], "account": record["account"],
                "account_origin": record["origin"], "has_password": record.get("has_password", False)}

    def status(self, job):
        """Describe local readiness for the agent without reading any secret or exposing its key."""
        try:
            return account_status(self.store.get("employer_account", employer_key(job)))
        except ValueError:
            return "incomplete"  # An unclear employer needs a manual check.
