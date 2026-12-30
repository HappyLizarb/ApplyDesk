"""Explicit deletion removes selected bytes and invalidates dependent unfinished work."""

import json
from unittest.mock import patch

from agent_server_helpers import AgentServerFixture
from hub_fixture import HubFixture
from applydesk.hub_runs import JOB_IN_PROGRESS
from applydesk.document_deletion import DocumentDeletion
from applydesk.documents import DocumentService
from workspace_fixture import stored_document


class DocumentDeletionTests(HubFixture):
    def setUp(self):
        """Use synthetic files and a private workspace without connected accounts."""
        super().setUp()
        self.deletion = DocumentDeletion(self.w)

    def test_unused_resume_removes_bytes_previews_text_and_registry(self):
        """Deleting an unused upload is a physical deletion, not a hidden library row."""
        self.w.tasks["import"] = {"id": "import", "status": "done", "result": self.resume}
        profile = self.w.profile()
        self.deletion.delete({"document_id": "resume"})
        self.assertFalse((self.w.docs.root / "resume").exists())
        self.assertNotIn("resume", json.loads(self.w.docs.manifest_path.read_text()))
        self.assertEqual(self.w.resumes.list(), [])
        self.assertEqual(self.w.profile(), profile)
        self.assertNotIn("import", self.w.tasks)
        with self.assertRaisesRegex(ValueError, "not found"):
            self.w.docs.asset(self.resume["source_path"])

    def test_deleting_used_resume_unlinks_it_and_flags_only_filled_forms(self):
        """Outcomes stay intact; only a form already filled with the file moves to Needs input."""
        jobs = {}
        for status in ("manual_review", "skipped", "submitted", "submission_unknown"):
            job = self.w.store.add_job("https://example.test/" + status)
            self.w.store.job(job["id"], status=status, resume_id="resume")
            jobs[status] = job["id"]
        sent = self.w.store.add_job("https://example.test/sent")["id"]
        self.w.store.job(sent, status="manual_review", manual_status="submitted", resume_id="resume")  # The user sent this form.
        self.w.store.remove_jobs([jobs["skipped"]])  # As the agent's skip leaves it.
        self.deletion.delete({"document_id": "resume"})
        self.assertFalse((self.w.docs.root / "resume").exists())
        self.assertEqual(self.w.resumes.list(), [])
        for status, identity in jobs.items():
            with self.subTest(status=status):
                row = self.w.store.get("job", identity)
                self.assertEqual((row["status"], row["resume_id"]), ("needs_review" if status == "manual_review" else status, None))
        self.assertIn("Check the filled form", self.w.store.get("job", jobs["manual_review"])["exceptions"][0])
        row = self.w.store.get("job", sent)
        self.assertEqual((row["status"], row["resume_id"], row["exceptions"]), ("manual_review", None, []))

    def test_deleting_a_cover_letter_resets_its_job_and_flags_a_form_filled_with_it(self):
        """The row goes back to having no letter, and a form the letter was left on needs a check; other rows keep theirs."""
        self.document("letter", "document")
        filled, sent = (self.w.store.add_job("https://example.test/" + name)["id"] for name in ("filled", "sent"))
        self.w.store.job(filled, status="manual_review", cover_id="letter", cover_state="used")
        self.w.store.job(sent, status="submitted", cover_id="another-letter", cover_state="used", resume_id="resume")
        self.deletion.delete({"document_id": "letter"})
        row = self.w.store.get("job", filled)
        self.assertEqual((row["cover_id"], row["cover_state"], row["status"]), (None, "not_checked", "needs_review"))
        self.assertIn("Check the filled form", row["exceptions"][0])
        self.deletion.delete({"document_id": "resume"})
        row = self.w.store.get("job", sent)
        self.assertEqual((row["resume_id"], row["cover_id"], row["cover_state"], row["status"]), (None, "another-letter", "used", "submitted"))

    def test_deletion_removes_bytes_referenced_by_a_receipt(self):
        """A prior receipt cannot suppress the user’s explicit file deletion."""
        record = self.document("ledger", "resume")
        self.w.resumes.add(record["id"])
        self.w.store.job(self.job["id"], attachments=[{"document_id": record["id"]}])
        self.deletion.delete({"document_id": record["id"]})
        self.assertFalse((self.w.docs.root / record["id"]).exists())

    def test_deletion_waits_for_a_job_in_progress_but_not_an_unrelated_import(self):
        """A job in progress refuses deletion; an unrelated upload does not block removal."""
        self.w.tasks = {"import": {"status": "running"}}
        run = self.start()
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
            self.deletion.delete({"document_id": "resume"})
        self.assertTrue((self.w.docs.root / "resume").exists())
        self.finish(run, self.jobs[0])
        self.deletion.delete({"document_id": "resume"})
        self.assertFalse((self.w.docs.root / "resume").exists())

    def test_all_document_types_can_be_deleted_but_paths_are_rejected(self):
        """Transcripts and saved letters have the same deletion boundary."""
        for kind in ("transcript", "document"):
            record = self.document(kind, kind)
            self.deletion.delete({"document_id": record["id"]})
            self.assertFalse((self.w.docs.root / record["id"]).exists())
        for identity in ("../resume", "missing", "", 7):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                self.deletion.delete({"document_id": identity})

    def test_failed_manifest_write_restores_staged_bytes_before_restoring_selection(self):
        """A precommit metadata failure cannot leave a visible library entry with missing bytes."""
        with patch.object(self.w.docs, "_write_manifest", side_effect=OSError("Manifest write failed")):
            with self.assertRaises(OSError):
                self.deletion.delete({"document_id": "resume"})
        self.assertEqual(self.w.state()["resumes"][0]["id"], "resume")
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get("resume")))
        self.assertFalse((self.w.docs.root / ".deleting-resume").exists())

    def test_partial_byte_cleanup_stays_pending_without_restoring_deleted_reference(self):
        """Postcommit cleanup failure stays explicit and is retried on the next startup."""
        def partial_cleanup(directory):
            (directory / "page.png").unlink()
            raise OSError("Cannot remove remaining file")
        with patch("applydesk.document_deletion.shutil.rmtree", side_effect=partial_cleanup):
            result = self.deletion.delete({"document_id": "resume"})
        staged = self.w.docs.root / ".deleting-resume"
        self.assertTrue(result["cleanup_pending"])
        self.assertTrue((staged / "original.pdf").is_file())
        self.assertEqual(self.w.state()["resumes"], [])
        self.assertNotIn("resume", self.w.docs.manifest)
        DocumentService(self.w.docs.root)
        self.assertFalse(staged.exists())

    def test_exception_after_manifest_commit_does_not_restore_stale_library_reference(self):
        """The durable manifest, not an uncertain write acknowledgement, controls rollback."""
        original = self.w.docs._write_manifest
        def committed_then_failed(records):
            original(records)
            raise OSError("Write acknowledgement failed")
        with patch.object(self.w.docs, "_write_manifest", side_effect=committed_then_failed):
            result = self.deletion.delete({"document_id": "resume"})
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(self.w.state()["resumes"], [])
        self.assertFalse((self.w.docs.root / ".deleting-resume").exists())
        self.assertFalse((self.w.docs.root / "resume").exists())

    def test_startup_restores_a_directory_staged_before_manifest_commit(self):
        """A process interruption before commit preserves the original filename and bytes."""
        directory = self.w.docs.root / "resume"
        directory.rename(self.w.docs.root / ".deleting-resume")
        recovered = DocumentService(self.w.docs.root)
        self.assertTrue(recovered.verified_upload(recovered.get("resume")))
        self.assertEqual(recovered.get("resume")["filename"], self.resume["filename"])
        self.assertFalse((self.w.docs.root / ".deleting-resume").exists())

    def test_failed_resume_registry_write_leaves_file_manifest_and_dashboard_usable(self):
        """A database error cannot create a library reference to an already-deleted file."""
        original = self.w.store.put
        def fail_registry(kind, identity, value):
            if kind == "resume_library":
                raise OSError("Database write failed")
            return original(kind, identity, value)
        with patch.object(self.w.store, "put", side_effect=fail_registry):
            with self.assertRaisesRegex(OSError, "Database write failed"):
                self.deletion.delete({"document_id": "resume"})
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get("resume")))
        self.assertIn("resume", json.loads(self.w.docs.manifest_path.read_text()))
        self.assertEqual(self.w.state()["resumes"][0]["id"], "resume")



class DeleteEndpointTests(AgentServerFixture):
    def setUp(self):
        """One synthetic resume in a workspace served over loopback."""
        super().setUp()
        self.resume = stored_document(self.workspace.docs, "resume", "resume")
        self.workspace.resumes.add("resume")

    def test_delete_endpoint_requires_ui_credentials_and_old_assets_stop_resolving(self):
        """Only the explicit local UI action can remove a file, never the agent capability."""
        agent = {"Authorization": "Bearer " + self.server.token, "Content-Type": "application/json"}
        self.assertEqual(self.send("POST", "/api/document/delete", json.dumps({"document_id": "resume"}), agent)[0], 403)
        self.assertEqual(self.window("POST", "/api/document/delete", {"document_id": "resume"})[0], 200)
        for path in ("/api/document?id=resume", "/asset/" + self.resume["source_path"]):
            self.assertEqual(self.window("GET", path)[0], 400)

    def test_http_delete_is_refused_while_a_job_is_in_progress(self):
        """The UI reports the job in progress and keeps the file until the job finishes."""
        with patch.object(self.workspace.agent.runs, "require_idle", side_effect=ValueError(JOB_IN_PROGRESS)):
            reply = self.window("POST", "/api/document/delete", {"document_id": "resume"})
        self.assertEqual(reply, (400, {"error": JOB_IN_PROGRESS}))
        self.assertTrue((self.workspace.docs.root / "resume").exists())
