"""Uploaded resumes, each with the kind of job it is for; a blank job type means general purpose."""

from .agent_contract import object_fields
from .document_import import REPLACE_IN_PROFILE
from .profile import _string_list, text

GENERAL = "General"


class ResumeLibrary:
    def __init__(self, workspace):
        """Use the workspace's document manifest, preference store and edit lock together."""
        self.w = workspace

    def list(self):
        """Every active resume with its job preferences."""
        return [self._record(row) for row in self.w.store.get("resume_library", "main", [])]

    def _record(self, row):
        """Combine one uploaded file with the preferences from its active library row."""
        record = self.w.docs.get(row["document_id"])
        record.update(category=row["role"] or GENERAL, role=row["role"], years=row["years"], levels=row["levels"])
        return record

    def _entry(self, document_id):
        """Locate the selected row in the same library snapshot used for edits."""
        rows = self.w.store.get("resume_library", "main", [])
        current = next((row for row in rows if row["document_id"] == document_id), None)
        return rows, current

    def roles(self):
        """The job preferences written on resumes, in the profile's role format."""
        roles = []
        for row in self.w.store.get("resume_library", "main", []):
            role = {"name": row["role"], "years": row["years"], "levels": row["levels"]}
            if any(role.values()) and role not in roles:
                roles.append(role)
        return roles

    def add(self, document_id):
        """A new resume is general purpose until the user says what it is for."""
        with self.w.lock:
            rows = self.w.store.get("resume_library", "main", [])
            rows.append({"document_id": document_id, "role": "", "years": "", "levels": []})
            self.w.store.put("resume_library", "main", rows)

    def replace(self, document_id, replacement_id):
        """Put a newly uploaded file in a resume's place; it stays for the same kind of job, years and levels."""
        with self.w.lock:
            rows, current = self._entry(document_id)
            if not current:
                raise ValueError("Choose an active uploaded resume.")
            current["document_id"] = replacement_id
            self.w.store.put("resume_library", "main", rows)

    def save_details(self, data):
        """Save what one resume is for; other resumes may be for the same kind of job."""
        object_fields(data, ["document_id", "role", "years", "levels"])
        details = {"role": text(data["role"], 200), "years": text(data["years"], 50), "levels": _string_list(data["levels"])}
        with self.w.lock:
            rows, current = self._entry(data["document_id"])
            if not current or self.w.docs.get(current["document_id"])["kind"] != "resume":
                raise ValueError("Choose an active uploaded resume.")
            if any(current[key] != value for key, value in details.items()):
                current.update(details)
                self.w.store.put("resume_library", "main", rows)
                self.w.flag_filled_forms("Your resume preferences changed after this form was filled. Check the attached resume.")
            return current

    def selected(self, document_id, expected_sha256=None, *, with_bytes=False):
        """An explicitly named upload must remain active and match the run's original bytes."""
        with self.w.lock:
            _, row = self._entry(document_id)
            record = self._record(row) if row else None
            if not record or record["id"] != document_id or record["kind"] != "resume":
                raise ValueError("The selected resume is no longer available in Profile. Choose a current upload.")
            source = self.w.docs.verified_upload(record)
            if expected_sha256 is not None and record["source_sha256"] != expected_sha256:
                raise ValueError("The selected resume changed since this run was agreed. " + REPLACE_IN_PROFILE)
            return (record, source) if with_bytes else record
