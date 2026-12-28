"""Exercise changed applicant details and attachments through the live job tools with synthetic records."""

from pathlib import Path
from unittest.mock import patch

from hub_fixture import HubFixture


class JobRefreshTests(HubFixture):
    def setUp(self):
        """Use an approved, single-slot request and keep the second job for scope checks."""
        super().setUp()
        self.job_id = self.jobs[0]
        self.run = self.start(count=1)
        self.names = {"run_id": self.run["id"], "job_id": self.job_id}

    def test_changed_answers_stop_submission_without_losing_the_draft(self):
        """Refresh the same job, including employer answers withheld by read_profile."""
        first = self.begin(self.run, self.job_id)
        started = self.w.agent.runs.open_run()["in_progress"][self.job_id]["started_at"]
        profile = self.w.profile()
        profile["identity"]["city"] = "Oakland"
        profile["preferences"]["relative_companies"] = ["Example Co"]
        self.w.save_profile(profile)
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.reserve(self.run, self.job_id)
        self.assertEqual(self.w.store.all("submission_attempt"), [])
        self.assertEqual(self.call("workspace_overview")["open_run"]["remaining_count"], 1)
        current = self.call("refresh_job", self.names)
        applicant = current["applicant"]
        self.assertEqual(applicant["identity"]["city"], "Oakland")
        self.assertNotIn("relative_companies", applicant["preferences"])
        self.assertTrue(any(f["id"] == "application.relative_affiliation" and "yes" in f["text"]
                            for f in applicant["facts"]))
        self.assertEqual(self.w.agent.runs.open_run()["in_progress"][self.job_id]["started_at"], started)
        self.assertTrue(Path(first["resume"]["path"]).is_file())
        # The reply names every file the job may attach, so a checker or a second sub-agent needs no earlier reply.
        self.assertEqual(current["resume"], {key: first["resume"][key] for key in ("document_id", "filename", "path", "sha256")})
        self.assertNotIn("cover_letter", current)
        self.reserve(self.run, self.job_id)
        self.assertEqual(self.record(self.run, self.job_id)["run"]["submitted_count"], 1)

    def test_chat_answer_updates_a_fill_only_draft(self):
        """A fact recorded mid-job must reach the form review without spending a second slot."""
        run = self.start(count=1, mode="fill_only")
        self.begin(run, self.job_id)
        fact = {"text": "Preferred language is Python.", "kind": "preference", "basis": "User answered in chat"}
        result = self.call("record_facts", {"facts": [fact], "retract_ids": []})
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.finish(run, self.job_id, "filled", "Draft complete.")
        self.assertEqual(self.call("workspace_overview")["open_run"]["filled_count"], 0)
        fresh = self.call("refresh_job", {**self.names, "run_id": run["id"]})
        self.assertEqual(fresh["applicant"]["revision"], result["profile_revision"])
        self.assertEqual(fresh["applicant"]["chat_evidence"][0]["text"], fact["text"])
        self.assertEqual(self.finish(run, self.job_id, "filled", "Reviewed.")["run"]["filled_count"], 1)

    def test_refresh_replaces_only_the_changed_school_file(self):
        """The browser may show identical filenames for distinct school records."""
        profile = self.w.profile()
        for identity in ("first", "second", "new"):
            self.document(identity, "transcript")
        profile["education"] = [{"school_id": key, "institution": "Same University", "transcript_id": key}
                                for key in ("first", "second")]
        self.w.save_profile(profile)
        first = self.begin(self.run, self.job_id)
        old, kept = [Path(t["path"]) for t in first["transcripts"]]
        kept_time = kept.stat().st_mtime_ns
        profile["education"][0]["transcript_id"] = "new"
        self.w.save_profile(profile)
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.reserve(self.run, self.job_id)
        refreshed = self.call("refresh_job", self.names)
        self.assertEqual(refreshed["changed_school_ids"], ["first"])
        self.assertEqual([t["document_id"] for t in refreshed["transcripts"]], ["new", "second"])
        self.assertFalse(old.exists())
        self.assertEqual(kept.stat().st_mtime_ns, kept_time)
        approved = self.w.store.get("application_run", self.run["id"])["in_progress"][self.job_id]["upload_hashes"]
        self.assertEqual(set(approved), {first["resume"]["path"], str(kept), refreshed["transcripts"][0]["path"]})
        profile["education"] = []
        self.w.save_profile(profile)
        latest = self.call("refresh_job", self.names)
        self.assertEqual(latest["changed_school_ids"], ["first", "second"])
        self.assertEqual(latest["transcripts"], [])
        self.assertFalse(kept.exists())
        self.assertEqual(list(self.w.agent.runs.open_run()["in_progress"][self.job_id]["upload_hashes"]), [first["resume"]["path"]])

    def test_refresh_refuses_unconfirmed_or_foreign_drafts(self):
        """Unconfirmed changes block completion but still allow a handoff."""
        self.begin(self.run, self.job_id)
        with self.assertRaisesRegex(ValueError, "earlier agent session"):
            self.call("refresh_job", self.names, session="b" * 32)
        with self.assertRaisesRegex(ValueError, "not in progress"):
            self.call("refresh_job", {**self.names, "job_id": self.jobs[1]})
        self.w.save_profile({**self.w.profile(), "confirmed": False})
        for tool in ("reserve_submission", "refresh_job"):
            with self.subTest(tool=tool), self.assertRaisesRegex(ValueError, "confirm"):
                self.call(tool, self.names)
        result = self.finish(self.run, self.job_id, "needs_input", "Please confirm the updated profile.")
        self.assertEqual(result["run"]["remaining_count"], 1)
        with self.assertRaisesRegex(ValueError, "not in progress"):
            self.call("refresh_job", self.names)

    def test_reservation_can_always_record_its_receipt(self):
        """Changes after the reserved click cannot obscure its result or enable a repeat submission."""
        self.begin(self.run, self.job_id)
        self.reserve(self.run, self.job_id)
        self.w.save_profile({**self.w.profile(), "confirmed": False})
        for name in ("refresh_job", "reserve_submission"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "record_submission"):
                self.call(name, self.names)
        self.assertEqual(self.record(self.run, self.job_id)["status"], "submitted")

    def test_refresh_failure_does_not_permit_stale_completion(self):
        """A failed read or write must leave the previous revision guard in place until a successful retry."""
        self.begin(self.run, self.job_id)
        self.w.save_profile(self.w.profile())
        with patch("applydesk.hub_jobs.job_profile", side_effect=ValueError("Cannot refresh")):
            with self.assertRaisesRegex(ValueError, "Cannot refresh"):
                self.call("refresh_job", self.names)
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.reserve(self.run, self.job_id)
        with patch.object(self.w.agent.runs, "save", side_effect=OSError("Cannot save")):
            with self.assertRaisesRegex(OSError, "Cannot save"):
                self.call("refresh_job", self.names)
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.reserve(self.run, self.job_id)
        self.call("refresh_job", self.names)
        self.assertEqual(self.reserve(self.run, self.job_id)["status"], "reserved")
