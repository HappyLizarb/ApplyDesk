"""Run reports state what the submission ledger holds for an interrupted job."""

from workspace_fixture import WorkspaceFixture
from applydesk.run_records import save_run


class RunReportTests(WorkspaceFixture):
    """An interrupted job's report states what the submission ledger actually holds."""

    def setUp(self):
        """One approved submission run that has not finished any job."""
        super().setUp()
        self.run = {"id": "run", "mode": "submit", "limit": 1, "results": []}

    def report(self, interrupted_job_id):
        """Save the run with this interrupted job, then read it back as a fresh tool call would."""
        save_run(self.w, self.run, [interrupted_job_id] if interrupted_job_id else ())
        report = self.w.store.get("application_run", self.run["id"])
        counts = tuple(report[key] for key in ("attempted_count", "uncertain_count", "submitted_count", "remaining_count"))
        return report.get("interrupted_jobs"), counts

    def test_interrupted_job_before_submission_reports_no_attempt_or_receipt(self):
        """A job stopped before its click reports no attempt, and a later save drops the interruption."""
        interrupted, counts = self.report(self.job["id"])
        self.assertEqual(interrupted, [{"job_id": self.job["id"], "submission_status": "not_attempted", "receipt_confirmed": False}])
        self.assertEqual(counts, (0, 0, 0, 1))
        self.assertIsNone(self.report(None)[0])

    def test_interrupted_job_reports_its_reserved_attempt_separately(self):
        """A job stopped while reading its receipt keeps the ledger's actual uncertainty."""
        attempt = {"id": "attempt", "job_id": self.job["id"], "run_id": self.run["id"], "status": "submission_unknown", "receipt": {}}
        self.w.store.put("submission_attempt", "attempt", attempt)
        interrupted, counts = self.report(self.job["id"])
        self.assertEqual(interrupted, [{"job_id": self.job["id"], "submission_status": "submission_unknown", "receipt_confirmed": False}])
        self.assertEqual(counts, (1, 1, 0, 0))
