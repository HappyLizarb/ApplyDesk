"""Cover letter permissions, replacement, upload scope and tracker outcomes."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from applydesk.cover_letter import MAX_LENGTH
from applydesk.document_deletion import DocumentDeletion
from applydesk.documents import DocumentService
from applydesk.hub_runs import HubRuns, JOB_IN_PROGRESS
from applydesk.submission_ledger import attempt_key
from hub_fixture import LETTER, HubFixture

UPLOAD_HOOK = Path(__file__).resolve().parent.parent / "agent/.claude/hooks/browser_guard.py"


class LetterFixture(HubFixture):
    """Jobs on separate sites at separate companies, so several can be submitted in one test."""

    real_previews = False

    job_count = 0

    def setUp(self):
        super().setUp()
        self.jobs = [self.save(index, url=f"https://site{index}.example.test/jobs/{index}", company=f"Company {index}")["job_id"]
                     for index in range(4)]

    def row(self, job_id):
        return self.w.store.get("job", job_id)

    def saved_run(self, run):
        """The run record as the upload hook reads it from the database."""
        return self.w.store.get("application_run", run["id"])

    def written(self, run, job_id, text=LETTER):
        """Begin a job and save a letter for it."""
        self.begin(run, job_id)
        return self.letter(run, job_id, text)


class CoverLetterToolTests(LetterFixture):
    def test_a_second_letter_replaces_the_first_and_removes_its_files(self):
        run = self.start()
        first = self.written(run, self.jobs[0])
        second = self.letter(run, self.jobs[0], LETTER.replace("Hiring Team", "Company 0 team"))
        for key in ("document_id", "path", "sha256"):
            self.assertNotEqual(second[key], first[key])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.row(self.jobs[0])["cover_state"]), (second["document_id"], "generated"))
        self.assertFalse((self.w.docs.root / first["document_id"]).exists())
        self.assertNotIn(first["document_id"], json.loads(self.w.docs.manifest_path.read_text()))
        self.assertFalse(Path(first["path"]).parent.exists())
        resume = next(path for path in self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"] if Path(path).parent.name == "resume")
        self.assertEqual(list(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), [resume, second["path"]])
        self.assertEqual(hashlib.sha256(Path(second["path"]).read_bytes()).hexdigest(), second["sha256"])
        self.assertTrue(Path(resume).is_file())
        # refresh_job names the letter the job may attach now, for the main agent's review.
        self.assertEqual(self.call("refresh_job", {"run_id": run["id"], "job_id": self.jobs[0]})["cover_letter"], second)
        self.assertIn("Dear Company 0 team,", self.call("read_document", {"document_id": second["document_id"]})["text"])
        with self.assertRaisesRegex(ValueError, "not found"):
            self.call("read_document", {"document_id": first["document_id"]})
        self.assertEqual(len(self.w.docs.list_documents()), 2)  # The resume and the one letter.

    def test_rejects_invalid_arguments_before_writing_any_document(self):
        """A caller may supply only a complete, bounded letter for a specific job."""
        run = self.start()
        self.begin(run, self.jobs[0])
        with patch.object(DocumentService, "save_letter") as save:
            for arguments in ({"run_id": run["id"], "job_id": self.jobs[0]}, {"run_id": run["id"], "job_id": self.jobs[0], "text": LETTER, "filename": "x.pdf"}):
                with self.subTest(arguments=sorted(arguments)), self.assertRaisesRegex(ValueError, "Expected fields"):
                    self.call("write_cover_letter", arguments)
            for text in ("", " \n ", None, ["Dear Hiring Team,"]):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Pass the whole cover letter as text"):
                    self.letter(run, self.jobs[0], text)
            with self.assertRaisesRegex(ValueError, "at most 6,000 characters"):
                self.letter(run, self.jobs[0], "x" * (MAX_LENGTH + 1))
        save.assert_not_called()

    def test_a_letter_is_written_only_for_the_job_in_progress_and_never_after_its_submission_is_reserved(self):
        run = self.start()
        with patch.object(DocumentService, "save_letter") as save:
            with self.assertRaisesRegex(ValueError, "not in progress in the run. Call begin_job first"):
                self.letter(run, self.jobs[0])
            self.begin(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "not in progress"):
                self.letter(run, self.jobs[1])
            with self.assertRaisesRegex(ValueError, "earlier agent session"):
                self.call("write_cover_letter", {"run_id": run["id"], "job_id": self.jobs[0], "text": LETTER}, session="b" * 32)
            self.w.save_profile({**self.w.profile(), "confirmed": False})
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                self.letter(run, self.jobs[0])
            self.w.save_profile({**self.w.profile(), "confirmed": True})
            with self.assertRaisesRegex(ValueError, "refresh_job"):
                self.reserve(run, self.jobs[0])
            self.call("refresh_job", {"run_id": run["id"], "job_id": self.jobs[0]})
            self.reserve(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "A submission is reserved for this job"):
                self.letter(run, self.jobs[0])
            self.record(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "not in progress"):
                self.letter(run, self.jobs[0])
            self.call("end_application_run", {"run_id": run["id"]})
            with self.assertRaisesRegex(ValueError, "not open"):
                self.letter(run, self.jobs[0])
        save.assert_not_called()
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.row(self.jobs[0])["cover_state"]), (None, "not_checked"))
        self.assertEqual([record["id"] for record in self.w.docs.list_documents()], ["resume"])

    def test_a_renderer_failure_is_reported_without_file_paths_and_leaves_nothing_behind(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        hashes = self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]
        failure = RuntimeError(f"Document rendering failed: {self.w.docs.root}/letter.pdf")
        with patch("applydesk.documents.render_pdf", side_effect=failure), self.assertRaises(RuntimeError) as refused:
            self.letter(run, self.jobs[0])
        self.assertEqual(str(refused.exception), "ApplyDesk could not make a PDF of the cover letter. Record needs_input and "
                                                 "tell the user that the cover letter could not be created.")
        self.assertEqual([path.name for path in self.w.docs.root.iterdir() if path.is_dir()], ["resume"])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), (None, hashes))
        with patch.object(self.w.staging, "stage", side_effect=RuntimeError("ApplyDesk's upload folder is a link.")):
            with self.assertRaisesRegex(RuntimeError, "upload folder is a link"):
                self.letter(run, self.jobs[0])
        self.assertEqual([record["id"] for record in self.w.docs.list_documents()], ["resume"])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), (None, hashes))
        self.assertEqual(self.letter(run, self.jobs[0])["filename"], "Alex Test Cover Letter.pdf")  # The next try is unaffected.

    def test_begin_job_offers_a_letter_already_written_while_it_still_verifies(self):
        run = self.start()
        saved = self.written(run, self.jobs[0])
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        brief = self.begin(run, self.jobs[0])
        letter = brief["cover_letter"]
        self.assertEqual(set(letter), {"document_id", "filename", "path", "sha256", "text"})
        self.assertEqual({key: letter[key] for key in ("document_id", "filename", "sha256")},
                         {key: saved[key] for key in ("document_id", "filename", "sha256")})
        self.assertEqual(letter["text"], LETTER)  # As the agent passed it, without the letterhead ApplyDesk printed above it.
        self.assertEqual(hashlib.sha256(Path(letter["path"]).read_bytes()).hexdigest(), letter["sha256"])
        self.assertEqual(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"],
                         {brief["resume"]["path"]: brief["resume"]["sha256"], letter["path"]: letter["sha256"]})
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.assertNotIn("cover_letter", self.begin(run, self.jobs[1]))  # A letter belongs to one job.
        self.finish(run, self.jobs[1], "needs_input", "Which team?")
        record = self.w.docs.get(saved["document_id"])
        self.w.docs.asset(record["pdf_path"]).write_bytes(b"changed")
        brief = self.begin(run, self.jobs[0])  # A damaged letter must not block the job.
        self.assertNotIn("cover_letter", brief)
        self.assertEqual(list(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), [brief["resume"]["path"]])
        again = self.letter(run, self.jobs[0])  # Writing it again replaces the damaged one.
        self.assertEqual(self.row(self.jobs[0])["cover_id"], again["document_id"])
        self.assertNotIn(saved["document_id"], self.w.docs.manifest)

    def test_claude_codes_upload_hook_allows_the_letter_only_while_the_job_may_attach_it(self):
        """The hook reads the saved run on its own, so it is run here exactly as Claude Code runs it."""
        def allowed(path):
            call = {"tool_name": "mcp__claude-in-chrome__file_upload", "tool_input": {"paths": [path], "ref": "ref_1"}}
            done = subprocess.run([sys.executable, "-I", str(UPLOAD_HOOK)], input=json.dumps(call), capture_output=True, text=True,
                                  timeout=10, env={**os.environ, "APPLYDESK_DATA_DIR": str(self.w.root)})
            return done.returncode == 0
        run = self.start()
        first = self.written(run, self.jobs[0])
        self.assertTrue(allowed(first["path"]))
        second = self.letter(run, self.jobs[0])
        self.assertEqual((allowed(first["path"]), allowed(second["path"])), (False, True))
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.assertFalse(allowed(second["path"]))
        again = self.begin(run, self.jobs[0])["cover_letter"]
        self.assertTrue(allowed(again["path"]))
        self.assertFalse(allowed(str(self.w.docs.asset(self.w.docs.get(again["document_id"])["pdf_path"]))))  # Never the stored file.

    def test_a_letter_from_an_older_version_is_neither_offered_nor_deleted(self):
        old = self.document("old-letter", "document")
        self.w.docs._save({**old, "document_type": "cover", "job_id": self.jobs[0]})
        self.w.store.job(self.jobs[0], cover_id="old-letter", cover_state="required")
        run = self.start()
        self.assertNotIn("cover_letter", self.begin(run, self.jobs[0]))
        saved = self.letter(run, self.jobs[0])
        self.assertEqual(self.row(self.jobs[0])["cover_id"], saved["document_id"])
        self.assertTrue((self.w.docs.root / "old-letter/original.pdf").is_file())


class LetterUseTests(LetterFixture):
    def state(self, job_id):
        return self.row(job_id)["cover_state"]

    def test_a_letter_counts_as_used_once_the_form_was_sent_or_filled(self):
        run = self.start(count=4)
        sent, unknown, waiting, refused = self.jobs
        self.written(run, sent)
        self.reserve(run, sent)
        self.assertEqual(self.state(sent), "generated")
        self.record(run, sent)
        self.written(run, unknown)
        self.reserve(run, unknown)
        self.record(run, unknown, "unknown", "")
        self.written(run, waiting)
        self.finish(run, waiting, "needs_input", "Which team?")
        self.written(run, refused)
        self.reserve(run, refused)
        self.record(run, refused, "not_sent", "Phone number is required.")
        self.assertEqual([self.state(job) for job in self.jobs], ["used", "used", "generated", "generated"])
        self.reserve(run, refused)
        self.record(run, refused)
        self.assertEqual(self.state(refused), "used")
        run = self.start(mode="fill_only")
        self.begin(run, waiting)  # The letter written earlier is offered again and left on the filled form.
        self.finish(run, waiting, "filled", "Ready to submit.")
        self.assertEqual(self.state(waiting), "used")
        self.begin(run, waiting)
        earlier = self.row(waiting)["cover_id"]
        self.letter(run, waiting)  # A letter that replaces a used one has not been on any form yet.
        self.assertEqual((self.state(waiting), earlier in self.w.docs.manifest), ("generated", False))

    def test_a_click_left_in_flight_counts_the_letter_as_used_and_an_unfinished_form_does_not(self):
        reserved, unfinished, restarted, earlier = self.jobs
        run = self.start()
        self.written(run, reserved)
        self.reserve(run, reserved)
        self.call("end_application_run", {"run_id": run["id"]})
        run = self.start()
        self.written(run, unfinished)
        self.call("end_application_run", {"run_id": run["id"]})
        run = self.start()
        self.written(run, restarted)
        self.reserve(run, restarted)
        HubRuns(self.w.agent)  # What ApplyDesk builds at startup: the open run is interrupted mid-click.
        self.assertEqual([self.state(job) for job in self.jobs[:3]], ["used", "generated", "used"])
        # A reserved click that an earlier version left without an open run is settled at startup too.
        self.w.store.job(earlier, cover_id="letter", cover_state="generated", status="submitting")
        attempt = {"id": "attempt", "run_id": "earlier", "job_id": earlier, "status": "submitting", "started_at": "2026-01-01T00:00:00+00:00"}
        self.w.store.put("submission_attempt", attempt_key(self.row(earlier)), attempt)
        HubRuns(self.w.agent)
        self.assertEqual((self.row(earlier)["status"], self.state(earlier)), ("submission_unknown", "used"))

    def test_a_skipped_job_keeps_its_letter_for_when_its_link_is_added_again(self):
        run = self.start()
        saved = self.written(run, self.jobs[0])
        self.finish(run, self.jobs[0])
        row = self.row(self.jobs[0])
        self.assertEqual((bool(row["removed_at"]), row["cover_id"], row["cover_state"]), (True, saved["document_id"], "generated"))
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get(saved["document_id"])))
        self.w.add_job({"url": "https://site0.example.test/jobs/0"})
        self.assertEqual(self.begin(run, self.jobs[0])["cover_letter"]["document_id"], saved["document_id"])

    def test_deleting_the_letter_waits_for_the_job_and_then_resets_it(self):
        run = self.start(mode="fill_only")
        saved = self.written(run, self.jobs[0])
        deletion = DocumentDeletion(self.w)
        with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
            deletion.delete({"document_id": saved["document_id"]})
        self.finish(run, self.jobs[0], "filled", "Ready to submit.")
        self.assertEqual(self.state(self.jobs[0]), "used")
        deletion.delete({"document_id": saved["document_id"]})
        row = self.row(self.jobs[0])
        self.assertEqual((row["cover_id"], row["cover_state"], row["status"]), (None, "not_checked", "needs_review"))
        self.assertIn("A file was deleted: Alex Test Cover Letter.pdf. Check the filled form.", row["exceptions"])
        self.assertFalse((self.w.docs.root / saved["document_id"]).exists())
        self.assertNotIn("cover_letter", self.begin(self.start(), self.jobs[0]))


if __name__ == "__main__":
    unittest.main()
