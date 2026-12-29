"""Synthetic portal outcomes through the same MCP handlers the agent uses."""

import json
import uuid

from applydesk.employer_accounts import EmployerAccounts
from hub_fixture import HubFixture

SITE = "https://careers.example.test"
LOGIN = SITE + "/sign-in"


class PortalAccountTests(HubFixture):
    """Keep two jobs at the same employer and bind each action to its actual request."""

    def setUp(self):
        """Start the first synthetic job without any local login."""
        super().setUp()
        self.run = self.start()
        self.first = self.begin(self.run, self.jobs[0])
        self.scope = {"run_id": self.run["id"], "job_id": self.jobs[0], "sign_in_url": LOGIN}
        self.accounts = EmployerAccounts(self.w)

    def request(self, action="sign_in", **changes):
        """Ask for an account secret only for this employer and active job."""
        data = {**self.scope, "action": action, "max_length": None, **changes}
        return self.call("employer_account", data)

    def report(self, action, outcome="confirmed", session=None, **changes):
        """Report only the observed result, without conveying passwords or codes."""
        data = {**self.scope, "action": action, "outcome": outcome, **changes}
        return self.call("record_account_outcome", data, session)

    def save_existing(self, password="synthetic-existing"):
        """Save a portal login in the app from a job row."""
        self.accounts.save({"id": self.jobs[0], "account_origin": SITE,
                            "account": "alex@example.test", "password": password})

    def test_no_local_login_is_not_an_instruction_to_register(self):
        """The agent can prefer guest access without reserving a new account."""
        self.assertEqual(self.first["account"]["status"], "missing")
        reply = self.request()
        self.assertEqual(set(reply), {"status", "next", "sign_in_site"})
        self.assertEqual(reply["status"], "missing")
        self.assertIn("guest", reply["next"])
        self.assertEqual(self.w.store.all("employer_account"), [])
        with self.assertRaises(ValueError):
            self.report("sign_in")
        self.save_existing("")
        self.assertEqual(self.request()["status"], "incomplete")
        self.assertNotIn("password", self.request())
        with self.assertRaises(ValueError):
            self.request("create_account")

    def test_unknown_signup_can_resume_by_signing_in_to_the_same_account(self):
        """Allow one saved identity for a second job even if signup was interrupted."""
        created = self.request("create_account")
        self.assertEqual(self.report("create_account", "unknown")["status"], "pending_signup")
        self.finish(self.run, self.jobs[0], "needs_input", "Check signup.")
        second = self.begin(self.run, self.jobs[1])
        self.assertEqual(second["account"]["status"], "pending_signup")
        self.scope["job_id"] = self.jobs[1]
        with self.assertRaises(ValueError):
            self.request("create_account")
        self.assertEqual(self.request()["password"], created["password"])
        result = self.report("sign_in")
        self.assertEqual(result["status"], "confirmed")
        for data in (second, result, self.w.store.all("employer_account"), self.w.store.all("job")):
            self.assertNotIn(created["password"], json.dumps(data))

    def test_existing_email_rejects_signup_and_requires_the_actual_login(self):
        """A rejected registration never becomes a guessed password for the existing account."""
        generated = self.request("create_account")
        self.assertEqual(self.report("create_account", "rejected")["status"], "rejected")
        self.assertNotIn(generated["password"], self.w.secrets.values.values())
        self.assertNotIn("password", self.request())
        with self.assertRaises(ValueError):
            self.request("create_account")
        self.save_existing()
        self.assertEqual(self.request()["password"], "synthetic-existing")
        self.assertEqual(self.report("sign_in")["status"], "confirmed")

    def test_only_a_matching_issued_action_can_be_consumed_and_only_once(self):
        """Checking each scope boundary must leave the genuine result available."""
        self.request("create_account")
        for changes in ({"action": "sign_in"}, {"job_id": self.jobs[1]}, {"session": uuid.uuid4().hex},
                        {"sign_in_url": "https://another.example.test/login"}, {"outcome": "invented"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.report(**{"action": "create_account", **changes})
        result = self.report("create_account", sign_in_url=SITE + "/finish")
        self.assertEqual(result["status"], "confirmed")
        with self.assertRaises(ValueError):
            self.report("create_account")

    def test_resuming_the_same_job_does_not_reauthorize_old_reports(self):
        """A delayed result must not alter a later attempt at the same job."""
        self.request("create_account")
        self.finish(self.run, self.jobs[0], "needs_input", "Check signup.")
        self.begin(self.run, self.jobs[0])
        with self.assertRaises(ValueError):
            self.report("create_account")
        self.assertEqual(self.request()["status"], "pending_signup")

    def test_rejected_reset_keeps_the_prior_login_and_retires_the_candidate(self):
        """A failed reset leaves no candidate secret."""
        self.save_existing()
        candidate = self.request("reset_password")
        self.assertEqual(candidate["status"], "pending_reset")
        self.assertEqual(self.report("reset_password", "rejected")["status"], "saved")
        self.assertNotIn(candidate["password"], self.w.secrets.values.values())
        self.assertEqual(self.request()["password"], "synthetic-existing")

    def test_uncertain_reset_survives_interruption_without_overwriting_the_prior_login(self):
        """Leave an uncertain reset for the user to resolve without sending either password."""
        self.save_existing()
        candidate = self.request("reset_password")
        self.assertEqual(self.report("reset_password", "unknown")["status"], "pending_reset")
        self.call("end_application_run", {"run_id": self.run["id"]})
        self.run = self.start()
        self.scope["run_id"] = self.run["id"]
        self.assertEqual(self.begin(self.run, self.jobs[0])["account"]["status"], "pending_reset")
        self.assertNotIn("password", self.request())
        account, = self.accounts.listing()
        self.assertEqual(self.accounts.reveal({"id": account["id"]})["password"], "synthetic-existing")
        for action in ("create_account", "reset_password"):
            with self.assertRaises(ValueError):
                self.request(action)
        with self.assertRaises(ValueError):
            self.report("reset_password")
        self.save_existing("synthetic-corrected")
        self.assertNotIn(candidate["password"], self.w.secrets.values.values())
        self.assertEqual(self.request()["password"], "synthetic-corrected")

    def test_manual_correction_invalidates_an_inflight_reset(self):
        """A user correction always takes precedence over an old result."""
        self.save_existing()
        self.request("reset_password")
        self.save_existing("synthetic-corrected")
        with self.assertRaises(ValueError):
            self.report("reset_password")
        self.assertEqual(self.request()["password"], "synthetic-corrected")

    def test_failed_sign_in_does_not_begin_recovery(self):
        """Rejecting a login never initiates recovery or permits a fresh registration."""
        self.save_existing()
        self.request()
        self.assertEqual(self.report("sign_in", "rejected")["status"], "rejected")
        self.assertNotIn("password", self.request())
        record, = self.w.store.all("employer_account")
        self.assertNotIn("reset_key", record)
        self.assertEqual(self.accounts.reveal({"id": record["id"]})["password"], "synthetic-existing")
        with self.assertRaises(ValueError):
            self.request("create_account")

    def test_recovery_waits_for_chat_approval_and_preserves_the_job(self):
        """A declined or unanswered recovery question leaves the original account and application intact."""
        forms = " ".join(self.call("application_rules", {"topic": "forms"})["rules"].split())
        self.assertIn("Wait for approval before opening recovery or requesting an email", forms)
        self.assertIn("If approval is declined or absent, record `needs_input` and close the tab", forms)
        self.save_existing()
        self.request()
        self.report("sign_in", "rejected")
        result = self.finish(self.run, self.jobs[0], "needs_input", "Sign in to the employer portal.")
        self.assertEqual(result["run"]["remaining_count"], self.run["limit"])
        self.assertEqual(self.begin(self.run, self.jobs[0])["account"]["status"], "rejected")
        self.assertNotIn("password", self.request())
        record, = self.w.store.all("employer_account")
        self.assertNotIn("reset_key", record)
        self.assertEqual(self.accounts.reveal({"id": record["id"]})["password"], "synthetic-existing")

    def test_the_accounts_page_learns_of_a_confirmed_reset(self):
        """The page reads passwords again only when its list of accounts changes, so a new password must change the list."""
        self.save_existing()
        candidate = self.request("reset_password")
        staged = self.accounts.listing()
        self.report("reset_password")
        self.assertNotEqual(self.accounts.listing(), staged)
        self.assertEqual(self.accounts.reveal({"id": staged[0]["id"]})["password"], candidate["password"])

    def test_approved_reset_after_a_rejected_login_restores_sign_in(self):
        """Once the applicant approves recovery, the replacement works only after portal confirmation."""
        self.save_existing()
        self.request()
        self.report("sign_in", "rejected")
        candidate = self.request("reset_password")
        self.assertNotIn("password", self.request())
        self.assertEqual(self.report("reset_password")["status"], "confirmed")
        self.assertEqual(self.request()["password"], candidate["password"])

    def test_confirmed_reset_retires_prior_credentials_and_outstanding_actions(self):
        """An older login report cannot override an issued or confirmed reset."""
        self.save_existing()
        previous = self.request()
        replacement = self.request("reset_password")
        with self.assertRaises(ValueError):
            self.report("sign_in", "rejected")
        self.assertNotIn("password", self.request())
        result = self.report("reset_password")
        self.assertEqual(result["status"], "confirmed")
        self.assertNotIn(previous["password"], self.w.secrets.values.values())
        with self.assertRaises(ValueError):
            self.report("sign_in", "rejected")
        self.assertEqual(self.request()["password"], replacement["password"])
        self.assertNotIn(replacement["password"], str(self.w.store.all("employer_account")))

    def test_interrupted_reset_preserves_the_old_password(self):
        """A new job cannot take over an old reset."""
        self.save_existing()
        self.request("reset_password")
        self.finish(self.run, self.jobs[0], "needs_input", "Review the login.")
        self.begin(self.run, self.jobs[1])
        self.scope["job_id"] = self.jobs[1]
        with self.assertRaises(ValueError):
            self.report("reset_password")
        self.assertNotIn("password", self.request())

    def test_missing_reset_secret_never_replaces_the_working_password(self):
        """A missing replacement still requires a user check and leaves the saved login intact."""
        self.save_existing()
        self.request("reset_password")
        account, = self.w.store.all("employer_account")
        self.w.secrets.delete(account["reset_key"])
        with self.assertRaisesRegex(ValueError, "pending password"):
            self.report("reset_password")
        self.assertNotIn("password", self.request())
        self.assertEqual(self.report("reset_password", "rejected")["status"], "saved")
        self.assertEqual(self.request()["password"], "synthetic-existing")

    def test_reset_needs_the_same_origin_and_an_issued_password_before_submit(self):
        """Reset requests and outcomes stop at the same site and job boundaries."""
        self.save_existing()
        with self.assertRaises(ValueError):
            self.request("reset_password", sign_in_url="https://other.example.test")
        self.request("reset_password")
        with self.assertRaises(ValueError):
            self.report("reset_password", sign_in_url="https://other.example.test")
        self.reserve(self.run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "reserved"):
            self.report("reset_password")
        with self.assertRaisesRegex(ValueError, "reserved"):
            self.request()
