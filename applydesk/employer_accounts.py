"""One durable applicant account per known employer, shared across its roles."""

import secrets
import uuid
from urllib.parse import urlsplit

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

    def _legacy(self, job, key):
        """Adopt consistent old bindings without claiming that an earlier signup succeeded."""
        rows = [row for row in self._related(key)
                if row.get("account") or row.get("account_origin") or row.get("has_password")]
        if not rows:
            return None
        if any(not row.get("account") or not row.get("account_origin") for row in rows):
            raise ValueError("An existing employer account has no verified origin. Sign in manually.")
        identities = {(row["account"].strip(), https_origin(row["account_origin"])) for row in rows}
        if len(identities) != 1:
            raise ValueError("Conflicting accounts exist for this employer. Resolve them manually before continuing.")
        account, origin = identities.pop()
        record = self._new(job, key, account, origin, "existing_or_uncertain")
        record["legacy_ids"] = [row["id"] for row in rows]
        return record

    def _new(self, job, key, account, origin, status):
        """Random secret identifiers remain unique across separate local workspaces."""
        return {"id": key, "company": job["company"], "account": account, "origin": origin,
                "secret_key": "employer-account:" + uuid.uuid4().hex, "status": status,
                "claimed_origins": [origin], "created_at": now()}

    def _password(self, record):
        """Migrate matching legacy secrets only after the destination has been validated."""
        password = self.w.secrets.get(record["secret_key"])
        if not record.get("legacy_ids"):
            return password
        existing = [self.w.secrets.get("account:" + identity) for identity in record["legacy_ids"]]
        values = {value for value in [password, *existing] if value}
        if len(values) > 1:
            raise ValueError("Conflicting saved passwords exist for this employer. Sign in manually.")
        password = next(iter(values), None)
        if password:
            self.w.secrets.set(record["secret_key"], password)
        record.pop("legacy_ids")
        record["has_password"] = bool(password)
        self.store.put("employer_account", record["id"], record)
        return password

    def credentials(self, job, origin, realm, action, max_length=None):
        """Reserve before any external write, and never retry an existing or uncertain signup; every role shares the account."""
        with self.store.lock:
            job, key = self._job(job)
            record = self.store.get("employer_account", key) or self._legacy(job, key)
            if record and action == "create_account":
                raise ValueError("An account or signup attempt already exists for this employer. Use Sign in or account recovery; no second account will be created.")
            if record:
                self._check_scope(record, origin, realm)
                password = self._password(record)
            elif action == "create_account":
                record, password = self._reserve(job, key, origin, realm, max_length)
            else:
                raise ValueError("Save this employer's existing account in the application row, or sign in manually.")
            if not password:
                raise ValueError("Enter this employer account's password in the application row, or sign in manually.")
            record.update(realm=realm, has_password=True)
            self.store.put("employer_account", key, record)
            self._attach(job, record)
            return record["account"], password

    def _check_scope(self, record, origin, realm):
        """A path is an extra boundary, not proof of a shared recruiting site's tenant."""
        if record["origin"] != origin or record.get("realm") not in {None, realm}:
            raise ValueError("The employer's sign-in website or account scope changed. Sign in manually.")
        conflicts = [item for item in self.store.all("employer_account")
                     if item["id"] != record["id"] and item.get("realm") == realm]
        if conflicts:
            raise ValueError("This sign-in page is shared by another employer identity. Sign in manually.")

    def _reserve(self, job, key, origin, realm, max_length=None):
        """A persisted reservation survives crashes, failed fills, and uncertain HTTP responses."""
        if any(item.get("realm") == realm or origin in {*item.get("claimed_origins", []), item.get("origin")}
               for item in self.store.all("employer_account")):
            raise ValueError("An employer account already uses this sign-in website. Verify the existing account manually.")
        if any(row.get("account_origin") and https_origin(row["account_origin"]) == origin
               for row in self.store.all("job") if row.get("account") or row.get("has_password")):
            raise ValueError("A previous employer account uses this website. Reuse it or sign in manually.")
        if self.w.secrets.get("account:" + job["id"]):
            raise ValueError("This saved password has no verified origin. Save the account again or sign in manually.")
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
        """A fresh password for the employer's own reset form; it replaces the saved one right away."""
        with self.store.lock:
            job, key = self._job(job)
            record = self.store.get("employer_account", key)
            if not record:
                raise ValueError("No account is saved for this employer. Sign in manually, or create an account.")
            if record["origin"] != origin:
                raise ValueError("This reset page is on a different website than the saved account. Ask the user.")
            password = new_password(max_length)
            self.w.secrets.set(record["secret_key"], password)
            record.update(has_password=True, reset_at=now())
            self.store.put("employer_account", key, record)
            self._attach(job, record)
            return record["account"], password

    def save(self, data):
        """Explicitly confirm one existing account for all roles at this employer."""
        parsed = urlsplit(str(data.get("account_origin", "")))
        origin = https_origin(str(data.get("account_origin", "")))
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("Enter the exact HTTPS sign-in origin, without a path, credentials, or query.")
        account = str(data.get("account", "")).strip()
        if not account or len(account) > 500:
            raise ValueError("Enter the employer account email or username.")
        with self.store.lock:
            job, key = self._job(data)
            record = self.store.get("employer_account", key) or self._legacy(job, key)
            if record and record["account"] != account:
                raise ValueError("This employer already has a different saved account. Reuse it or resolve the account manually.")
            if record and record["origin"] != origin and not data.get("password"):
                raise ValueError("Enter the password again when changing the sign-in origin.")
            record = record or self._new(job, key, account, origin, "saved")
            return self._save_password(job, record, origin, data.get("password"))

    def _save_password(self, job, record, origin, password):
        """Keep the registry even if saving the password fails; saving is not a successful external login."""
        record["claimed_origins"] = sorted({*record.get("claimed_origins", []), record["origin"], origin})
        if record["origin"] != origin:
            record.pop("realm", None)
            record.update(secret_key="employer-account:" + uuid.uuid4().hex, has_password=False)
            record.pop("legacy_ids", None)
        record.update(origin=origin, status="saved")
        self.store.put("employer_account", record["id"], record)
        if password:
            self.w.secrets.set(record["secret_key"], str(password))
            record.pop("legacy_ids", None)
            record["has_password"] = True
        else:
            record["has_password"] = bool(self._password(record))
        self.store.put("employer_account", record["id"], record)
        for related in self._related(record["id"]):
            self._attach(related, record)
        return self.store.get("job", job["id"])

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
            password = self._password(self._saved(data["id"]))
        if not password:
            raise ValueError("No password is saved for this account.")
        return {"password": password}

    def update(self, data):
        """Correct the saved username or password; a blank password keeps the current one."""
        object_fields(data, ["id", "account", "password"])
        if not all(isinstance(value, str) for value in data.values()) or len(data["password"]) > 1000:
            raise ValueError("Enter the account and password as text.")
        account = data["account"].strip()
        if not account or len(account) > 500:
            raise ValueError("Enter the employer account email or username.")
        self.w.agent.runs.require_idle()
        with self.store.lock:
            record = self._saved(data["id"])
            if data["password"]:
                self.w.secrets.set(record["secret_key"], data["password"])
                record.pop("legacy_ids", None)
                record.update(has_password=True, status="saved")
            record["account"] = account
            self.store.put("employer_account", record["id"], record)
            for job in self._related(record["id"]):
                self._attach(job, record)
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
