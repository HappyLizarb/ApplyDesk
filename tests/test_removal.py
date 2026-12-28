"""Removal tests use local synthetic jobs."""

from unittest.mock import Mock

from applydesk.workspace import Workspace
from workspace_fixture import EmptyWorkspace


class RemovalTests(EmptyWorkspace):
    def setUp(self):
        super().setUp()
        self.jobs = [self.w.store.add_job(f"https://example.test/jobs/{index}") for index in range(3)]

    def test_bulk_removal_retains_records_documents_and_other_rows(self):
        # Only selected rows disappear; source and document references remain intact.
        job = self.w.store.job(self.jobs[0]["id"], resume_id="resume", account="example",
                               details="Required: testing.", history=[{"message": "Saved"}])
        document = self.w.docs.root / "keep.txt"
        document.write_text("Keep this document")
        ids = [job["id"], self.jobs[1]["id"]]
        self.assertEqual(self.w.remove_jobs({"ids": ids + ids}), {"removed": 2})
        self.assertEqual([row["id"] for row in self.w.state()["jobs"]], [self.jobs[2]["id"]])
        retained = self.w.store.get("job", job["id"])
        self.assertTrue(retained.pop("removed_at"))
        self.assertEqual(retained, job)
        self.assertEqual(document.read_text(), "Keep this document")
        self.assertEqual(self.w.remove_jobs({"ids": ids}), {"removed": 2})

    def test_invalid_selection_never_partially_removes(self):
        # Validate the entire request before touching any record.
        for ids in (None, [], "id", [False], [""], [self.jobs[0]["id"], "missing"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.w.remove_jobs({"ids": ids})
            self.assertEqual(len(self.w.state()["jobs"]), 3)

    def test_running_task_blocks_removal(self):
        # A preparation cannot race with removal.
        self.w.tasks["prepare"] = {"status": "running"}
        with self.assertRaises(ValueError):
            self.w.remove_jobs({"ids": [self.jobs[0]["id"]]})
        self.assertEqual(len(self.w.state()["jobs"]), 3)

    def test_removal_survives_restart_and_explicit_add_restores(self):
        # Automatic exclusion persists; an intentional Add link can recover the row.
        job = self.jobs[0]
        self.w.remove_jobs({"ids": [job["id"]]})
        self.w.close()
        self.w = Workspace(self.temp.name, secrets=Mock())
        self.assertEqual(len(self.w.state()["jobs"]), 2)
        restored = self.w.add_job({"url": job["url"]})
        self.assertEqual(restored["id"], job["id"])
        self.assertFalse(restored["removed_at"])
        self.assertEqual(len(self.w.state()["jobs"]), 3)

    def test_add_link_brings_a_skipped_application_back_as_not_started(self):
        # A skipped row is removed; adding its link again starts it over, and any other row comes back as it was.
        skipped, marked, submitted = (job["id"] for job in self.jobs)
        self.w.store.job(skipped, status="skipped", progress="Requires five years of experience.")
        self.w.store.job(marked, status="needs_review")
        self.w.store.job(submitted, status="submitted", manual_status="needs_review")
        self.w.remove_jobs({"ids": [skipped, marked, submitted]})
        restored = [self.w.add_job({"url": job["url"]}) for job in self.jobs]
        self.assertEqual([(job["status"], job.get("manual_status"), job["removed_at"]) for job in restored],
                         [("new", None, None), ("needs_review", None, None), ("submitted", "needs_review", None)])
        self.assertEqual(restored[0]["progress"], "Requires five years of experience.")
        self.assertEqual(len(self.w.state()["jobs"]), 3)

    def test_add_link_finds_a_skipped_application_under_another_spelling_of_its_link(self):
        # A link copied from the browser often carries tracking or a trailing slash; it is still the same listing.
        skipped = self.jobs[0]
        for spelling in (skipped["url"] + "/", skipped["url"] + "?utm_source=newsletter", skipped["url"] + "#apply",
                         skipped["url"].replace("https://example.test", "HTTPS://EXAMPLE.test")):
            self.w.store.job(skipped["id"], status="skipped")
            self.w.remove_jobs({"ids": [skipped["id"]]})
            with self.subTest(spelling=spelling):
                restored = self.w.add_job({"url": spelling})
                self.assertEqual((restored["id"], restored["status"], restored["removed_at"], restored["url"]),
                                 (skipped["id"], "new", None, skipped["url"]))
        self.assertEqual(self.w.add_job({"url": skipped["url"] + "?utm_medium=email"})["id"], skipped["id"])  # In the tracker again.
        self.assertNotEqual(self.w.add_job({"url": skipped["url"] + "?gh_jid=7"})["id"], skipped["id"])  # Names another job.
        self.assertEqual(len(self.w.store.all("job")), 4)

    def test_removed_jobs_cannot_be_started(self):
        # A stale request cannot begin an application for a hidden row.
        job = self.jobs[0]
        self.w.remove_jobs({"ids": [job["id"]]})
        with self.assertRaisesRegex(ValueError, "not been removed"):
            self.w.store.begin_preparation(job["id"])
