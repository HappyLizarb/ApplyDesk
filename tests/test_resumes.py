"""Uploaded resumes: their job preferences, in-app copies and replacing a file."""

import base64
import json
import hashlib
from pathlib import Path
import shutil
from unittest.mock import patch

from applydesk.document_deletion import DocumentDeletion
from applydesk.hub_runs import JOB_IN_PROGRESS
from hub_fixture import HubFixture
from workspace_fixture import EmptyWorkspace, WorkspaceFixture
from test_documents import legacy_upload, sample_pdf


def resume_upload(filename="Resume.pdf", content=None, **details):
    """A resume upload exactly as the window posts it."""
    content = sample_pdf() if content is None else content
    return {"filename": filename, "kind": "resume", "data": base64.b64encode(content).decode(), **details}


class ResumeTests(EmptyWorkspace):
    real_previews = False

    def upload(self, filename="Resume.pdf", content=None):
        """Run the real import with synthetic documents; only the page images are stand-ins."""
        return self.w.import_file(resume_upload(filename, content))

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

    def test_pdf_is_kept_as_an_exact_copy_inside_the_workspace(self):
        """The stored original is the same file used for preview and verification."""
        content = sample_pdf()
        document = self.upload("Original.pdf", content)
        stored = self.w.docs.asset(document["source_path"])
        self.assertEqual(stored, self.w.docs.root / document["id"] / "original.pdf")
        self.assertEqual(stored.read_bytes(), content)
        self.assertEqual(self.w.docs.original_bytes(document["id"]), content)
        self.assertEqual(document["source_sha256"], hashlib.sha256(content).hexdigest())
        self.assertTrue(document["text"].strip())
        self.assertNotIn("template_id", document)
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get(document["id"])))

    def test_the_users_own_folder_is_never_read_after_import_and_stays_out_of_state(self):
        chosen = Path(self.temp.name) / "Folder chosen by applicant"
        chosen.mkdir()
        source = chosen / "Jane Example — Resume.PDF"
        data = sample_pdf()
        source.write_bytes(data)
        record = self.upload(source.name, source.read_bytes())  # The browser hands over a name and bytes, never a folder.
        shutil.rmtree(chosen)
        self.assertEqual(record["filename"], "Jane Example — Resume.PDF")
        self.assertEqual(self.w.resumes.selected(record["id"], record["source_sha256"])["id"], record["id"])
        self.assertEqual(self.w.docs.asset_bytes(record["source_path"]), ("original.pdf", data))
        state = json.dumps(self.w.state(), default=str)
        for private in (str(chosen), str(Path(self.temp.name).resolve())):
            self.assertNotIn(private, state)
        directory = self.w.docs.root / record["id"]
        self.assertFalse((directory / ".location").exists())
        for private in ("manifest.json", record["id"] + "/.location", record["id"] + "/selected-original"):
            with self.assertRaises(ValueError):
                self.w.docs.asset_bytes(private)
        DocumentDeletion(self.w).delete({"document_id": record["id"]})
        self.assertFalse(directory.exists())

    def test_changed_original_is_rejected(self):
        document = self.upload()
        self.w.docs.asset(document["source_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.w.resumes.selected(document["id"])
        with self.assertRaisesRegex(ValueError, "resume changed"):
            self.w.docs.original_bytes(document["id"])

    def test_an_unreadable_resume_is_refused_in_one_plain_sentence_and_leaves_nothing_behind(self):
        """A renderer's own words can name files in the data folder, so they never reach the window."""
        failure = RuntimeError("Document rendering failed: Couldn't open file '/Users/example/data/documents/1/original.pdf'")
        with patch("applydesk.documents.render_pdf", side_effect=failure):
            with self.assertRaisesRegex(ValueError, r"^Cannot read or preview this resume\. Upload a readable PDF\.$"):
                self.upload()
        with self.assertRaisesRegex(ValueError, r"^Cannot read or preview this resume\."):
            self.upload("Broken.pdf", b"%PDF-1.7 not a real document")
        with self.assertRaisesRegex(ValueError, "^Upload a nonempty PDF"):
            self.upload("Notes.txt", b"plain text")
        self.assertEqual((self.w.docs.manifest, self.w.resumes.list()), ({}, []))
        self.assertEqual([path.name for path in self.w.docs.root.iterdir()], [])


class ReplacedResumeTests(HubFixture):
    """Replace puts a newly uploaded file in a resume's place."""

    real_previews = False

    def replace(self, identity="resume", content=None):
        """Upload a file over the named resume, as Replace in the window does."""
        return self.w.import_file(resume_upload("New resume.pdf", content, replace=identity))

    def test_legacy_resume_is_viewable_but_needs_a_pdf_replacement_before_use(self):
        """An old preview must never be substituted for an applicant's original."""
        record = legacy_upload(self.w.docs, "resume")
        self.assertEqual(self.w.docs.preview("resume")["pdf_path"], record["pdf_path"])
        self.assertEqual(self.w.docs.asset_bytes(record["pdf_path"])[1], b"synthetic PDF source")
        with self.assertRaisesRegex(ValueError, "asset not found"):
            self.w.docs.asset_bytes(record["source_path"])
        self.assertEqual(self.call("workspace_overview")["documents"], [])
        with self.assertRaisesRegex(ValueError, "Replace this file with a PDF"):
            self.call("read_document", {"document_id": "resume"})
        run = self.start()
        with self.assertRaisesRegex(ValueError, "Replace this file with a PDF"):
            self.begin(run, self.jobs[0])
        self.assertEqual((self.w.docs.root / record["source_path"]).read_bytes(), b"legacy source")
        new = self.replace()
        self.assertEqual(self.begin(run, self.jobs[0], resume_id=new["id"])["resume"]["filename"], "New resume.pdf")

    def test_the_replacement_keeps_the_job_details_and_the_unused_old_file_is_deleted(self):
        self.w.resumes.save_details({"document_id": "resume", "role": "Hardware", "years": "2", "levels": ["Associate"]})
        self.w.store.job(self.job["id"], status="manual_review")  # A form filled with the earlier file.
        content = sample_pdf()
        new = self.replace(content=content)
        row, = self.w.state()["resumes"]
        self.assertEqual((row["id"], row["filename"], row["role"], row["years"], row["levels"]),
                         (new["id"], "New resume.pdf", "Hardware", "2", ["Associate"]))
        self.assertEqual(self.w.docs.original_bytes(new["id"]), content)
        self.assertEqual(list(self.w.docs.manifest), [new["id"]])
        self.assertFalse((self.w.docs.root / "resume").exists())
        filled = self.w.store.get("job", self.job["id"])
        self.assertEqual((filled["status"], filled["exceptions"]),
                         ("needs_review", ["Your resume changed after this form was filled. Check the attached resume."]))

    def test_an_old_file_that_an_application_still_names_is_kept(self):
        """A removed application and an upload ledger both still say which file was sent."""
        for identity in ("sent", "attached"):
            self.document(identity, "resume")
            self.w.resumes.add(identity)
        self.w.store.job(self.jobs[0], resume_id="sent", status="submitted")
        self.w.remove_jobs({"ids": [self.jobs[0]]})
        self.w.store.job(self.jobs[1], attachments=[{"document_id": "attached"}])
        replacements = [self.replace(identity)["id"] for identity in ("sent", "attached")]
        self.assertEqual([row["id"] for row in self.w.resumes.list()], ["resume", *replacements])
        for identity in ("sent", "attached"):
            self.assertEqual(self.w.docs.original_bytes(identity), b"synthetic PDF source")
        self.assertEqual(self.w.store.get("job", self.jobs[0])["resume_id"], "sent")

    def test_an_old_file_kept_for_a_job_is_deleted_once_that_job_begins_again_with_the_newer_one(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        new = self.replace()
        self.assertEqual(self.w.docs.original_bytes("resume"), b"synthetic PDF source")  # Kept: the job still names it.
        self.begin(run, self.jobs[0], resume_id=new["id"])
        self.assertEqual(list(self.w.docs.manifest), [new["id"]])
        self.assertFalse((self.w.docs.root / "resume").exists())
        self.assertEqual(self.w.store.get("job", self.jobs[0])["resume_id"], new["id"])

    def test_a_resume_still_in_the_library_stays_when_a_job_begins_again_with_another_one(self):
        other = self.w.import_file(resume_upload("Other.pdf"))
        run = self.start()
        self.begin(run, self.jobs[0])
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.begin(run, self.jobs[0], resume_id=other["id"])
        self.assertEqual(sorted(self.w.docs.manifest), sorted(["resume", other["id"]]))
        self.assertEqual(self.w.docs.original_bytes("resume"), b"synthetic PDF source")

    def test_a_replacement_that_fails_after_the_swap_still_leaves_no_unused_old_file(self):
        with patch.object(self.w, "flag_filled_forms", side_effect=RuntimeError("synthetic")), self.assertRaisesRegex(RuntimeError, "synthetic"):
            self.replace()
        (row,) = self.w.resumes.list()
        self.assertEqual(list(self.w.docs.manifest), [row["id"]])  # The library names the new file, and the old one is gone.
        self.assertFalse((self.w.docs.root / "resume").exists())

    def test_replacing_is_refused_while_a_job_is_in_progress(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        with patch.object(self.w.docs, "import_file") as importer:
            with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
                self.replace()
        importer.assert_not_called()
        self.assertEqual([row["id"] for row in self.w.resumes.list()], ["resume"])
        self.finish(run, self.jobs[0])
        new = self.replace()
        self.assertEqual([row["id"] for row in self.w.resumes.list()], [new["id"]])

    def test_an_open_run_carries_on_with_the_replacement(self):
        run, content = self.start(), sample_pdf()
        new = self.replace(content=content)
        self.assertEqual(self.w.store.get("application_run", run["id"])["resume_hashes"], {new["id"]: new["source_sha256"]})
        with self.assertRaisesRegex(ValueError, "when the run started"):
            self.begin(run, self.jobs[0])  # The replaced file is no longer a choice.
        resume = self.begin(run, self.jobs[0], resume_id=new["id"])["resume"]
        self.assertEqual((Path(resume["path"]).name, resume["sha256"]), ("New resume.pdf", new["source_sha256"]))
        self.assertEqual(Path(resume["path"]).read_bytes(), content)

    def test_replacing_a_resume_added_after_the_run_started_does_not_add_it_to_the_run(self):
        run = self.start()
        later = self.w.import_file(resume_upload("Later.pdf"))
        newer = self.replace(later["id"])
        self.assertEqual(list(self.w.store.get("application_run", run["id"])["resume_hashes"]), ["resume"])
        with self.assertRaisesRegex(ValueError, "when the run started"):
            self.begin(run, self.jobs[0], resume_id=newer["id"])

    def test_an_unknown_resume_cannot_be_replaced_and_the_upload_is_discarded(self):
        for identity in ("missing", ""):
            with self.subTest(identity=identity), self.assertRaisesRegex(ValueError, "active uploaded resume"):
                self.replace(identity)
        self.assertEqual(list(self.w.docs.manifest), ["resume"])
        self.assertEqual({path.name for path in self.w.docs.root.iterdir()}, {"manifest.json", "resume"})

    def test_a_failed_library_write_discards_the_new_upload(self):
        """A database error cannot leave a stored file that no resume row names."""
        original = self.w.store.put

        def fail_registry(kind, identity, value):
            if kind == "resume_library":
                raise OSError("Database write failed")
            return original(kind, identity, value)
        for details in ({}, {"replace": "resume"}):
            with self.subTest(details=details), patch.object(self.w.store, "put", side_effect=fail_registry):
                with self.assertRaisesRegex(OSError, "Database write failed"):
                    self.w.import_file(resume_upload(**details))
        self.assertEqual(list(self.w.docs.manifest), ["resume"])
        self.assertEqual([row["id"] for row in self.w.resumes.list()], ["resume"])
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get("resume")))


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
        self.w.docs._save({**self.chosen, "source_sha256": digest, "sha256": digest})
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get(self.chosen["id"])))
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
