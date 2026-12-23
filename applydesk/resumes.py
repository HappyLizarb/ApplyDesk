"""Uploaded resumes, each with the kind of job it is for; a blank job type means general purpose."""

from .agent_contract import object_fields
from .profile import _string_list, profile_with_defaults, text

GENERAL = "General"


class ResumeLibrary:
    def __init__(self, workspace):
        self.w = workspace
        self._adopt_profile_roles()

    def _adopt_profile_roles(self):
        """Older versions tagged resumes with roles listed in the profile; move each role onto its resume once."""
        rows = self.w.store.get("resume_library", "main", [])
        if all("role" in row for row in rows):
            return
        saved = profile_with_defaults(self.w.store.get("profile", "main", {}))["industries"]
        roles = {role["name"].strip().casefold(): role for role in saved}
        for row in rows:
            if "role" not in row:
                tag = row.pop("category", "").strip()
                match = roles.get(tag.casefold(), {}) if tag else {}
                row.update(role="" if tag.casefold() == GENERAL.casefold() else tag,
                           years=match.get("years", ""), levels=match.get("levels", []))
        self.w.store.put("resume_library", "main", rows)

    def list(self):
        """Every active resume with its job preferences."""
        return [{**self.w.docs.get(row["document_id"]), "category": row["role"] or GENERAL,
                 **{key: row[key] for key in ("role", "years", "levels")}}
                for row in self.w.store.get("resume_library", "main", [])]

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

    def save_details(self, data):
        """Save what one resume is for; other resumes may be for the same kind of job."""
        object_fields(data, ["document_id", "role", "years", "levels"])
        details = {"role": text(data["role"], 200), "years": text(data["years"], 50), "levels": _string_list(data["levels"])}
        with self.w.lock:
            rows = self.w.store.get("resume_library", "main", [])
            current = next((row for row in rows if row["document_id"] == data["document_id"]), None)
            if not current or self.w.docs.get(current["document_id"])["kind"] != "resume":
                raise ValueError("Choose an active uploaded resume.")
            if any(current[key] != value for key, value in details.items()):
                current.update(details)
                self.w.store.put("resume_library", "main", rows)
                self.w.flag_filled_forms("Your resume preferences changed after this form was filled. Check the attached resume.")
            return current

    def selected(self, document_id, expected_sha256=None):
        """An explicitly named upload must remain active and match the run's original bytes."""
        with self.w.lock:
            record = next((row for row in self.list() if row["id"] == document_id), None)
            if not record or record["kind"] != "resume":
                raise ValueError("The selected resume is no longer available in Profile. Choose a current upload.")
            self.w.docs.verify(record["id"])
            if expected_sha256 is not None and record["source_sha256"] != expected_sha256:
                raise ValueError("The selected resume changed since this run was agreed. Choose the file again.")
            return record
