"""Uploaded resumes and their job preferences, immutable original bytes and their private locations."""

import json
import hashlib
from pathlib import Path

from applydesk.document_deletion import DocumentDeletion
from applydesk.resumes import ResumeLibrary
from workspace_fixture import EmptyWorkspace, WorkspaceFixture
from test_documents import sample_docx, sample_pdf


class ResumeTests(EmptyWorkspace):
    def upload(self, filename="Resume.pdf", content=None):
        """Run the real import and renderer with synthetic documents."""
        content = sample_pdf() if content is None else content
        source = Path(self.temp.name) / filename
        source.write_bytes(content)
        return self.w.import_local_resume(source)

    def details(self, document, role="", years="", levels=()):
        return self.w.resumes.save_details({"document_id": document["id"], "role": role, "years": years, "levels": list(levels)})

    def test_a_new_resume_is_general_purpose_until_described(self):
        document = self.upload()
        self.assertEqual([row["category"] for row in self.w.resumes.list()], ["General"])
        self.assertEqual(self.w.profile()["industries"], [])
        self.details(document, "  Engineering ", "2", ["Associate", "Associate"])
        row = self.w.state()["resumes"][0]
        self.assertEqual((row["category"], row["role"], row["years"], row["levels"]), ("Engineering", "Engineering", "2", ["Associate"]))
        self.details(document)
        self.assertEqual(self.w.resumes.list()[0]["category"], "General")

    def test_two_resumes_may_be_for_the_same_job_and_only_filled_forms_are_flagged(self):
        first, second = self.upload(), self.upload("New.pdf")
        self.details(first, "Engineering")
        filled, submitted = self.w.store.add_job("https://example.test/job"), self.w.store.add_job("https://example.test/submitted")
        self.w.store.job(filled["id"], resume_id=first["id"], status="manual_review")
        self.w.store.job(submitted["id"], resume_id=first["id"], status="submitted")
        self.details(first, "Engineering")
        self.assertEqual(self.w.store.get("job", filled["id"])["status"], "manual_review")
        self.details(second, "Engineering")
        self.assertEqual([row["id"] for row in self.w.resumes.list()], [first["id"], second["id"]])
        self.assertEqual([role["name"] for role in self.w.profile()["industries"]], ["Engineering"])
        self.assertIn("resume preferences changed", self.w.store.get("job", filled["id"])["exceptions"][0])
        self.assertEqual(self.w.store.get("job", submitted["id"])["status"], "submitted")

    def test_details_become_profile_roles_that_a_profile_save_cannot_overwrite(self):
        document = self.upload()
        self.details(document, "Engineering", "2", ["Senior"])
        profile = self.w.profile()
        profile["identity"].update(legal_name="Example Person", email="person@example.test")
        saved = self.w.save_profile({**profile, "confirmed": True, "industries": [{"name": "Old role", "years": "9", "levels": []}]})
        self.assertEqual(saved["industries"], [{"name": "Engineering", "years": "2", "levels": ["Senior"]}])
        self.assertEqual(saved["preferences"]["levels"], ["Senior"])
        self.details(document, "Finance", "3")
        profile = self.w.profile()
        self.assertTrue(profile["confirmed"])
        self.assertEqual([fact["text"] for fact in profile["facts"] if fact["kind"] == "industries"], ["name: Finance; years: 3"])
        DocumentDeletion(self.w).delete({"document_id": document["id"]})
        self.assertEqual(self.w.profile()["industries"], [])

    def test_invalid_details_are_refused(self):
        document = self.upload()
        good = {"document_id": document["id"], "role": "", "years": "", "levels": []}
        for bad in ({"document_id": "missing"}, {"role": "x" * 201}, {"role": ["x"]}, {"years": None}, {"levels": "Senior"}, {"extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.w.resumes.save_details({**good, **bad})

    def test_older_tags_take_their_role_details_from_the_profile_once(self):
        roles = [{"name": "Hardware Engineer", "years": "1", "levels": ["Entry level", "Associate"]}]
        self.w.store.put("profile", "main", {**self.w.profile(), "industries": roles})
        ids = [self.upload(name)["id"] for name in ("A.pdf", "B.pdf", "C.pdf")]
        tags = ["hardware engineer", "General", ""]
        self.w.store.put("resume_library", "main", [{"document_id": i, "category": tag} for i, tag in zip(ids, tags)])
        library = ResumeLibrary(self.w)
        self.assertEqual([(row["role"], row["years"], row["levels"]) for row in library.list()],
                         [("hardware engineer", "1", ["Entry level", "Associate"]), ("", "", []), ("", "", [])])
        stored = self.w.store.get("resume_library", "main")
        ResumeLibrary(self.w)
        self.assertEqual(self.w.store.get("resume_library", "main"), stored)

    def test_pdf_and_docx_upload_from_the_original_file_only(self):
        for filename, content in (("Original.pdf", sample_pdf()), ("Original.docx", sample_docx())):
            with self.subTest(filename=filename):
                document = self.upload(filename, content)
                path = self.w.docs.source_file(document, for_upload=True)
                self.assertEqual(path, Path(self.temp.name) / filename)
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual(document["source_sha256"], hashlib.sha256(content).hexdigest())
                self.assertTrue(document["blocks"])
                self.assertNotIn("template_id", document)

    def test_picker_preserves_name_location_permissions_and_keeps_the_path_private(self):
        chosen = Path(self.temp.name) / "Folder chosen by applicant"
        chosen.mkdir()
        source = chosen / "Jane Example — Resume.PDF"
        data = sample_pdf()
        source.write_bytes(data)
        source.chmod(0o640)
        record = self.w.import_local_resume(source)
        self.assertEqual(self.w.docs.source_file(record, for_upload=True), source)
        self.assertEqual(self.w.docs.asset_bytes(record["source_path"]), (source.name, data))
        self.assertNotIn(str(chosen), json.dumps(self.w.state(), default=str))
        self.assertEqual({p.name for p in chosen.iterdir()}, {source.name})
        self.assertEqual(source.stat().st_mode & 0o777, 0o640)
        directory = self.w.docs.root / record["id"]
        self.assertFalse(any(p.suffix.lower() == ".pdf" for p in directory.rglob("*")))
        for private in ("manifest.json", record["id"] + "/.location", record["id"] + "/.location.pdf"):
            with self.assertRaises(ValueError):
                self.w.docs.asset_bytes(private)
        DocumentDeletion(self.w).delete({"document_id": record["id"]})
        self.assertFalse(directory.exists())
        self.assertEqual(source.read_bytes(), data)

    def test_moved_replaced_or_symlinked_source_requires_reselection_even_with_matching_bytes(self):
        original = self.upload("Selected resume.pdf")
        source = self.w.docs.source_file(original, for_upload=True)
        moved = source.with_name("Moved resume.pdf")
        source.rename(moved)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.w.docs.source_file(original, for_upload=True)
        source.write_bytes(moved.read_bytes())
        with self.assertRaisesRegex(ValueError, "replaced"):
            self.w.docs.asset_bytes(original["source_path"])
        source.unlink()
        source.symlink_to(moved)
        with self.assertRaisesRegex(ValueError, "link"):
            self.w.docs.source_file(original, for_upload=True)
        with self.assertRaisesRegex(ValueError, "link"):
            self.w.import_local_resume(source)

    def test_legacy_resume_can_be_read_but_requires_a_new_native_selection_to_attach(self):
        directory = self.w.docs.root / "legacy"
        directory.mkdir()
        data = sample_pdf()
        source = directory / "Same Name.pdf"
        source.write_bytes(data)
        alias = "legacy/Same Name.pdf"
        record = self.w.docs._save({"id": "legacy", "kind": "resume", "filename": source.name, "source_path": alias,
                                    "pdf_path": alias, "source_sha256": hashlib.sha256(data).hexdigest()})
        self.assertEqual(self.w.docs.asset_bytes(alias), (source.name, data))
        with self.assertRaisesRegex(ValueError, "Choose the original resume again"):
            self.w.docs.source_file(record, for_upload=True)

    def test_changed_original_is_rejected(self):
        document = self.upload()
        self.w.docs.asset(document["source_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.w.resumes.selected(document["id"])

class RunResumeTests(WorkspaceFixture):
    """Use local synthetic files; no provider or employer receives a test document."""

    def setUp(self):
        super().setUp()
        self.chosen = self.document("chosen", "resume")
        self.w.resumes.add(self.chosen["id"])
        self.choice = {"id": self.chosen["id"], "sha256": self.chosen["source_sha256"]}

    def test_updated_manifest_does_not_replace_the_run_hash(self):
        """A newly valid document version must still match the separately pinned run digest."""
        source = self.w.docs.asset(self.chosen["source_path"])
        source.write_bytes(b"new version")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.w.docs._save({**self.chosen, "source_sha256": digest, "sha256": digest, "source_size": len(source.read_bytes())})
        self.assertTrue(self.w.docs.verify(self.chosen["id"]))
        with self.assertRaisesRegex(ValueError, "since this run"):
            self.w.resumes.selected(self.chosen["id"], self.choice["sha256"])

    def test_deleted_upload_preserves_outcome_but_removes_local_bytes(self):
        """Deleting a chosen upload cannot make a new run silently use General instead."""
        historical = self.w.store.add_job("https://example.test/jobs/history")
        self.w.store.job(historical["id"], resume_id=self.chosen["id"], status="submitted")
        DocumentDeletion(self.w).delete({"document_id": self.chosen["id"]})
        with self.assertRaisesRegex(ValueError, "no longer available"):
            self.w.resumes.selected(self.chosen["id"], self.choice["sha256"])
        self.assertFalse((self.w.docs.root / self.chosen["id"]).exists())
        self.assertIsNone(self.w.store.get("job", historical["id"])["resume_id"])
        self.assertEqual(self.w.store.get("job", historical["id"])["status"], "submitted")
