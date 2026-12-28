"""Delete selected local files while preserving application outcomes and saved profile facts."""

import json
import shutil

from .agent_contract import object_fields, string
from .profile_fields import detach_transcript


class DocumentDeletion:
    def __init__(self, workspace):
        self.w = workspace

    def delete(self, data):
        """Remove the selected original and its previews; refused while the agent is applying to a job."""
        object_fields(data, ["document_id"])
        identity = string(data["document_id"], 100)
        with self.w.lock:
            self.w.agent.runs.require_idle()
            record = self.w.docs.get(identity)
            jobs = self.w.store.all("job")
            detached = self._detach(record)
            try:
                cleanup_pending = self.w.docs.remove_upload(identity)
            except DeletionRecoveryError:
                raise
            except BaseException:
                if detached:
                    self.w.store.put(detached[0], "main", detached[1])
                raise
            profile_changed = bool(detached and detached[0] == "profile")
            self._invalidate(record, jobs, profile_changed)
            self._clear_cached(identity)
            return {"document_id": identity, "removed": True, "cleanup_pending": cleanup_pending}

    def discard_replaced(self, identity):
        """Delete a resume or cover letter that a newer one replaced, unless the resume library or an application's record, removed ones included, still names it."""
        library = {row["document_id"] for row in self.w.store.get("resume_library", "main", [])}
        if (identity not in self.w.docs.manifest or identity in library
                or any(self._references(job, identity) for job in self.w.store.all("job"))):
            return
        self.w.docs.remove_upload(identity)
        self._clear_cached(identity)

    def _detach(self, record):
        """Persist selected-file removal first; a failed deletion restores the prior selection."""
        identity, kind = record["id"], record["kind"]
        if kind == "resume":
            kind, previous = "resume_library", self.w.store.get("resume_library", "main", [])
            updated = [row for row in previous if row["document_id"] != identity]
        elif kind == "transcript":
            kind, previous = "profile", self.w.profile()
            updated = detach_transcript(previous, identity)
        else:
            return None
        if updated == previous:
            return None
        self.w.store.put(kind, "main", updated)
        return kind, previous

    def _references(self, job, identity):
        """Current selections and historical upload ledgers identify affected applications."""
        references = {job.get("resume_id"), job.get("cover_id")}
        references.update(item.get("document_id") for item in job.get("attachments", []))
        return identity in references

    def _invalidate(self, record, jobs, profile_changed):
        """Unlink the file from its rows; forms already filled with it, or with the changed profile, need a check."""
        identity = record["id"]
        reason = "A file was deleted: " + (record.get("filename") or record.get("title") or "document")
        for job in jobs:
            filled = job["status"] == "manual_review" and not job.get("removed_at")
            if not self._references(job, identity) and not (profile_changed and filled):
                continue
            changes = {key: None for key in ("resume_id", "cover_id") if job.get(key) == identity}
            if "cover_id" in changes:
                changes["cover_state"] = "not_checked"  # As before a letter was written for this job.
            if filled:
                changes.update(status="needs_review", exceptions=[reason + ". Check the filled form."])
            self.w.store.job(job["id"], event=reason, **changes)

    def _clear_cached(self, identity):
        """Discard finished import results that name this file."""
        for name, task in list(self.w.tasks.items()):
            result = task.get("result")
            if task["status"] != "running" and isinstance(result, dict) and identity in {result.get("id"), result.get("document_id")}:
                self.w.tasks.pop(name)


class DeletionRecoveryError(RuntimeError):
    """Keep references detached when a staged operation requires startup recovery."""


def _cleanup(directory):
    """Report incomplete physical cleanup without undoing a committed library deletion."""
    try:
        if directory.exists():
            shutil.rmtree(directory)
        return False
    except OSError:
        return True


def _committed(service, identity):
    """The durable manifest decides whether a failed write can still be rolled back."""
    try:
        records = json.loads(service.manifest_path.read_text())
    except (OSError, ValueError) as error:
        raise DeletionRecoveryError("File removal was interrupted. Restart ApplyDesk to recover it.") from error
    service.manifest = records
    return identity not in records


def remove_unused(service, identity):
    """Rename first, commit metadata second, and only then begin irreversible byte cleanup."""
    directory = service.root / identity
    staged = service.root / (".deleting-" + identity)
    if directory.is_symlink() or directory.resolve().parent != service.root or staged.exists() or staged.is_symlink():
        raise ValueError("Invalid document directory or unfinished file removal.")
    if directory.exists():
        directory.rename(staged)
    try:
        service._write_manifest({key: value for key, value in service.manifest.items() if key != identity})
    except BaseException:
        if not _committed(service, identity):
            try:
                if staged.exists():
                    staged.rename(directory)
            except OSError as error:
                raise DeletionRecoveryError("File removal was interrupted. Restart ApplyDesk to recover it.") from error
            raise
    return _cleanup(staged)


def recover_deletions(root, manifest):
    """Restore precommit files or retry postcommit cleanup after an interrupted app session."""
    for staged in root.glob(".deleting-*"):
        if staged.is_symlink() or not staged.is_dir():
            continue
        identity = staged.name.removeprefix(".deleting-")
        directory = root / identity
        if identity not in manifest:
            _cleanup(staged)
        elif not directory.exists():
            try:
                staged.rename(directory)
            except OSError:
                continue
