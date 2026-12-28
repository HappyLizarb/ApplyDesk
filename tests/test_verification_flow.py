"""Run email actions through the agent boundary using synthetic Gmail and Chrome only."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from applydesk.mailbox import MAX_MESSAGE
from applydesk.tool_catalog import READ_ONLY_TOOLS
from hub_fixture import HubFixture
from test_mailbox import ADDRESS, SITE, connect, message

VERIFY = SITE + "/verify-email?token=private-synthetic-ticket"
MAGIC = SITE + "/auth/magic?token=private-synthetic-sign-in"
PASS = "mx.google.com; dkim=pass; dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=example.test"


def confirmation(link=VERIFY, auth=PASS, **headers):
    """An ordinary recruiting email with a link in its HTML alternative."""
    if auth:
        headers["Authentication_Results"] = auth
    headers.setdefault("To", ADDRESS)
    return message("careers@example.test", "Example Co Careers", "Confirm your email.",
                   f'<a href="{link}"><strong>Verify your email</strong></a>', **headers)


class VerificationFlowTests(HubFixture):
    def setUp(self):
        """Begin one job before delivering any mail. The real launcher is never called."""
        super().setUp()
        self.google = connect(self, self.w)
        self.run = self.start()
        self.job_id = self.jobs[0]
        self.begin(self.run, self.job_id)
        self.request = {"run_id": self.run["id"], "job_id": self.job_id,
                        "sign_in_url": SITE + "/login", "purpose": "confirm_email"}
        entry = self.w.agent.runs.open_run()["in_progress"][self.job_id]
        entry["started_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.launch = self.enterContext(patch("applydesk.applicant_access.open_employer_link"))

    def test_one_verified_confirmation_opens_without_exposing_the_ticket(self):
        """Only the launcher sees the URL. The tool is never advertised as a read-only lookup."""
        self.google.deliver((1, confirmation()))
        result = self.call("open_sign_in_link", self.request)
        self.assertNotIn("open_sign_in_link", READ_ONLY_TOOLS)
        self.assertEqual(self.google.steps(), ["refresh", "list", "metadata", "raw"])
        self.assertEqual(result, {"status": "opened", "purpose": "confirm_email"})
        self.launch.assert_called_once_with(VERIFY)
        self.assertNotIn("private-synthetic", str(self.w.state()))
        self.assertNotIn("private-synthetic", str(self.w.agent.runs.open_run()))
        self.assertNotIn("private-synthetic", str(self.call("workspace_overview")))
        with self.assertRaisesRegex(ValueError, "already handled"):
            self.call("open_sign_in_link", self.request)
        self.launch.assert_called_once()

    def test_only_a_confirmed_account_can_add_a_different_origin(self):
        """An alternate employer site must have a successful prior sign-in."""
        site = "https://accounts.example.test"
        link = MAGIC.replace(SITE, site)
        self.google.deliver((1, message("careers@example.test", "Example Co Careers", "Sign in: " + link,
                                        To=ADDRESS, Authentication_Results=PASS)))
        request = {**self.request, "purpose": "sign_in", "sign_in_url": site}
        signup = {key: request[key] for key in ("job_id", "run_id", "sign_in_url")}
        signup["action"] = "create_account"
        self.call("employer_account", {**signup, "max_length": None})
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.call("open_sign_in_link", request)
        self.assertEqual(self.google.calls, [])
        self.call("record_account_outcome", {**signup, "outcome": "confirmed"})
        self.assertEqual(self.call("open_sign_in_link", request), {"status": "opened", "purpose": "sign_in"})
        self.launch.assert_called_once_with(link)

    def test_invalid_requests_never_reach_gmail(self):
        """The job, session, requested purpose and original site are checked before reading."""
        for change in ({"job_id": self.jobs[1]}, {"purpose": "reset"}, {"run_id": "ended"},
                       {"sign_in_url": SITE + "?token=unexpected"}, {"sign_in_url": SITE + "#fragment"},
                       {"sign_in_url": SITE + ":444/login"}, {"sign_in_url": "https://other.example.test"},
                       {"sign_in_url": "http://careers.example.test"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("open_sign_in_link", {**self.request, **change})
        with self.assertRaises(ValueError):
            self.call("open_sign_in_link", self.request, session="b" * 32)
        self.assertEqual(self.google.calls, [])
        self.launch.assert_not_called()

    def test_shared_recruiting_site_checks_the_employer_and_portal(self):
        """The same recruiting service may send emails about several different companies."""
        site = "https://sample.wd5.myworkdayjobs.com"
        job = self.save(3, url=site + "/jobs/3", company="Sample Robotics")["job_id"]
        self.begin(self.run, job)
        request = {**self.request, "job_id": job, "sign_in_url": site}
        link = site + "/en-US/External/verifyEmail/synthetic"
        auth = PASS.replace("example.test", "myworkday.com")
        for company in ("Other Employer", "Sample Robotics"):
            body = message("noreply@myworkday.com", f"{company} Careers", "Verify your email: " + link,
                           To=ADDRESS, Authentication_Results=auth)
            self.google.deliver((0, body))
            if company == "Other Employer":
                with self.assertRaisesRegex(ValueError, "No matching"):
                    self.call("open_sign_in_link", request)
                self.launch.assert_not_called()
            else:
                self.call("open_sign_in_link", request)
                self.launch.assert_called_once_with(link)

    def test_sender_authentication_and_exact_destination_are_required(self):
        """Skip unauthenticated mail, uncertain purposes, multiple senders and other origins."""
        cases = [confirmation(auth=None), confirmation(To="other@example.test"),
                 confirmation(auth=PASS.replace("google.com", "example.test")),
                 confirmation(auth=PASS.replace("header.from=example", "header.from=other")),
                 confirmation(auth=PASS.replace("dmarc=pass", "dmarc=fail")),
                 b"From: careers@example.test\r\n" + confirmation(),
                 b"Authentication-Results: mx.google.com; dmarc=none\r\n" + confirmation(),
                 confirmation(VERIFY.replace("careers.", "login.")), confirmation(MAGIC),
                 confirmation(SITE + "/reset-password?token=private-synthetic-ticket"),
                 confirmation() + b" " * MAX_MESSAGE]
        for index, content in enumerate(cases):
            self.google.deliver((1, content))
            with self.subTest(index=index), self.assertRaises(ValueError) as blocked:
                self.call("open_sign_in_link", self.request)
            self.assertNotIn("private-synthetic", str(blocked.exception))
        self.launch.assert_not_called()

    def test_newer_ambiguous_email_prevents_opening_an_older_link(self):
        """Newer mail with two different actions requires the user's judgment."""
        body = f"Confirm your email: {VERIFY}\nSign in: {MAGIC}"
        self.google.deliver((2, confirmation()), (1, message("careers@example.test", "Example Co Careers",
                                                             body, To=ADDRESS, Authentication_Results=PASS)))
        with self.assertRaisesRegex(ValueError, "user"):
            self.call("open_sign_in_link", self.request)
        self.launch.assert_not_called()

    def test_old_and_unrelated_mail_never_reaches_the_parser(self):
        """Keep the old sender and job-start filters even if a provider lists earlier mail."""
        self.google.search = False
        self.google.deliver((6, confirmation()), (1, message("mail@unrelated.test", "Example Co Careers", VERIFY)))
        with self.assertRaisesRegex(ValueError, "No matching"):
            self.call("open_sign_in_link", self.request)
        self.assertNotIn("raw", self.google.steps())
        self.launch.assert_not_called()

    def test_disconnect_during_lookup_cancels_the_handoff(self):
        """Revoking Gmail access also invalidates a lookup that was already in flight."""
        self.google.deliver((1, confirmation()))
        self.google.during["raw"] = lambda: self.w.mailbox.disconnect({})
        with self.assertRaises(ValueError):
            self.call("open_sign_in_link", self.request)
        self.launch.assert_not_called()

    def test_a_closed_job_cannot_open_a_pending_link(self):
        """An active job is required at dispatch even after the inbox returned valid mail."""
        self.google.deliver((1, confirmation()))
        self.google.during["raw"] = lambda: self.w.agent.runs.end(self.session, self.request)
        with self.assertRaises(ValueError):
            self.call("open_sign_in_link", self.request)
        self.launch.assert_not_called()

    def test_uncertain_launch_is_not_retried(self):
        """Chrome may already have handled the URL even if its reply timed out."""
        self.google.deliver((1, confirmation()))
        self.launch.side_effect = RuntimeError("No Chrome acknowledgement")
        with self.assertRaises(RuntimeError):
            self.call("open_sign_in_link", self.request)
        with self.assertRaisesRegex(ValueError, "already handled"):
            self.call("open_sign_in_link", self.request)
        self.launch.assert_called_once_with(VERIFY)

    def test_verification_does_not_consume_or_replace_a_submission(self):
        """After the one Submit click, only explicit employer confirmation ends the reservation."""
        self.reserve(self.run, self.job_id)
        self.google.deliver((1, confirmation()))
        self.call("open_sign_in_link", self.request)
        self.assertEqual(self.w.store.get("job", self.job_id)["status"], "submitting")
        with self.assertRaises(ValueError):
            self.reserve(self.run, self.job_id)
        self.record(self.run, self.job_id)
        self.assertEqual(len(self.w.store.all("submission_attempt")), 1)

    def test_captcha_stays_with_the_applicant_before_and_after_submit(self):
        """The agent reads these instructions at runtime, including during a reserved submission."""
        workflow = self.call("application_rules", {"topic": "workflow"})["rules"]
        submission = self.call("application_rules", {"topic": "submission"})["rules"]
        self.assertIn("ask the user to complete the check", " ".join(workflow.split()))
        self.assertIn("Wait for their reply, then take a fresh screenshot", workflow)
        self.assertIn("For a CAPTCHA, keep the tab open", submission)
        self.assertIn("Never click Submit again", " ".join(submission.split()))
        self.assertEqual(self.google.calls, [])
        self.launch.assert_not_called()
