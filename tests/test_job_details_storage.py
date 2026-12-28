"""Structured job fields persist without changing source captures or application state."""

import tempfile
import unittest

from applydesk.storage import Store


class JobDetailsStorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def store(self):
        """Open the store once the test's earlier records are in place; it closes before the folder is removed."""
        store = Store(self.directory.name)
        self.addCleanup(store.close)
        return store

    def test_manual_board_status_preserves_receipts_and_controls_future_preparation(self):
        store = self.store()
        job = store.add_job("https://example.test/job")
        change = {"id": job["id"], "previous": "new", "status": "submitted"}
        store.set_board_status(change)
        saved = store.get("job", job["id"])
        self.assertFalse(saved.get("submission_receipt"))
        self.assertEqual(saved["status"], "new")
        with self.assertRaisesRegex(ValueError, "manually marked Submitted"):
            store.begin_preparation(job["id"])
        with self.assertRaisesRegex(ValueError, "status changed"):
            store.set_board_status(dict(change, status="needs_review"))
        store.set_board_status(dict(change, previous="submitted", status="new"))
        store.begin_preparation(job["id"])
        with self.assertRaisesRegex(ValueError, "in progress"):
            store.set_board_status(dict(change, previous="preparing"))
        receipt = {"confirmed": True, "receipt": "Your application was received."}
        store.job(job["id"], status="submitted", submission_receipt=receipt)
        store.set_board_status(dict(change, previous="submitted", status="needs_review"))
        self.assertEqual(store.get("job", job["id"])["submission_receipt"], receipt)
        with self.assertRaisesRegex(ValueError, "submitted"):
            store.begin_preparation(job["id"])

    def test_only_not_started_needs_input_and_submitted_can_be_chosen(self):
        """Draft and Skipped are gone from the tracker, and no status the agent's work sets can be chosen by hand."""
        store = self.store()
        job = store.add_job("https://example.test/job")
        for status in ("draft", "skipped", "preparing", "manual_review", "submission_unknown", "Submitted", "", None):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "available application status"):
                store.set_board_status({"id": job["id"], "previous": "new", "status": status})
        self.assertEqual(store.get("job", job["id"]), job)
        previous = "new"
        for status in ("needs_review", "submitted", "new"):
            change = {"id": job["id"], "previous": previous, "status": status}
            self.assertEqual(store.set_board_status(change), {"id": job["id"], "manual_status": status})
            previous = status
        self.assertEqual([entry["message"] for entry in store.get("job", job["id"])["history"]],
                         ["Manually marked Needs input.", "Manually marked Submitted.", "Manually marked Not started."])

    def test_combined_capture_keeps_employer_only_requirements_and_pay(self):
        """Verified raw evidence from both pages is richer than the platform capture alone."""
        store = self.store()
        job = store.add_job("https://example.test/job")
        source = {"description": "• Responsibilities\n· Build tools."}
        combined = source["description"] + "\nEmployer job page:\nRequired Qualifications\n1. SQL.\n▪ Salary: $150,000 annually."
        saved = store.job(job["id"], recommendation_source=source, details=combined, details_origin="captured")
        self.assertEqual(saved["detail_sections"]["responsibilities"], "Build tools.")
        self.assertEqual(saved["detail_sections"]["required_qualifications"], "SQL.")
        self.assertEqual(saved["compensation"], "Salary: $150,000 annually.")
        self.assertEqual(saved["recommendation_source"], source)
        self.assertEqual(store.job(job["id"], progress="Checking")["details"], combined)

    def test_updates_reparse_and_source_capture_beats_summary(self):
        """A changed description cannot retain stale pay or prefer a generated summary."""
        store = self.store()
        job = store.add_job("https://example.test/job")
        self.assertEqual(job["compensation"], "")
        stored = store.job(job["id"], details="Responsibilities\nBuild.\nSalary: $90,000 annually.")
        self.assertIn("$90,000", stored["compensation"])
        updated = store.job(job["id"], details="Responsibilities\nReview code.")
        self.assertEqual(updated["compensation"], "")
        source = {"description": "Required Qualifications\n2) Python.\n· Salary: $120,000 annually."}
        saved = store.job(job["id"], recommendation_source=source, details="Generated summary")
        self.assertEqual(saved["recommendation_source"], source)
        self.assertEqual(saved["details"], "Generated summary")
        self.assertEqual(saved["detail_sections"]["required_qualifications"], "Python.")
        self.assertEqual(saved["compensation"], "Salary: $120,000 annually.")
