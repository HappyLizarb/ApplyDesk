"""Saving listings, serving rules, and secrets released only for the job in progress."""

from applydesk.employer_accounts import EmployerAccounts
from applydesk.tool_catalog import RULE_TOPICS
from hub_fixture import DESCRIPTION, HubFixture

SIGN_IN = "https://example.wd1.myworkdayjobs.com/en-US/careers/login"
QUESTION = "Have you ever been terminated or asked to resign from any job?"


class SaveJobTests(HubFixture):
    job_count = 1

    def test_listing_is_saved_once_and_removed_listings_stay_excluded(self):
        saved = self.w.store.get("job", self.jobs[0])
        self.assertEqual((saved["company"], saved["public_source"]["reported_by"]), ("Example Co", "agent"))
        self.assertEqual(self.save(0, url="https://careers.example.test/jobs/0?utm_source=x")["status"], "existing")
        self.w.remove_jobs({"ids": [self.jobs[0]]})
        self.assertEqual(self.save(0)["status"], "excluded")
        # A row the user added again for this listing is in the tracker, so it gets the listing and the removed one is passed over.
        again = self.w.store.add_job("https://careers.example.test/jobs/0/?utm_source=newsletter")
        self.assertEqual(self.save(0), {"status": "existing", "job_id": again["id"], "company": "Example Co", "title": "Hardware Engineer 0"})
        self.assertTrue(self.w.store.get("job", again["id"])["public_source"]["complete"])
        self.assertTrue(self.w.store.get("job", self.jobs[0])["removed_at"])

    def test_platform_listings_teasers_and_unknown_employers_are_refused(self):
        for changes in ({"url": "https://www.linkedin.com/jobs/view/1"}, {"url": "ftp://example.test/job"},
                        {"description": DESCRIPTION[:100]}, {"company": "Unknown company"}, {"title": " "}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save(5, **changes)
        self.assertEqual(len(self.w.store.all("job")), 2)


class RulesTests(HubFixture):
    job_count = 0

    def test_every_topic_is_served_and_unknown_topics_are_refused(self):
        for topic in RULE_TOPICS:
            with self.subTest(topic=topic):
                result = self.call("application_rules", {"topic": topic})
                self.assertTrue(result["rules"].startswith("# "))
        self.assertIn("## Screen only", self.call("application_rules", {"topic": "workflow"})["rules"])
        with self.assertRaisesRegex(ValueError, "Choose a topic"):
            self.call("application_rules", {"topic": "../workflow"})


class EmployerAccountTests(HubFixture):
    def account(self, run, job_id, action, url=SIGN_IN, max_length=None):
        """Ask for the employer's credentials on the page at url."""
        return self.call("employer_account", {"run_id": run["id"], "job_id": job_id, "sign_in_url": url,
                                              "action": action, "max_length": max_length})

    def test_one_generated_password_per_employer_shared_across_its_roles(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        created = self.account(run, self.jobs[0], "create_account")
        self.assertEqual((created["username"], created["sign_in_site"]), ("alex@example.test", "https://example.wd1.myworkdayjobs.com"))
        self.assertGreaterEqual(len(created["password"]), 24)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.account(run, self.jobs[0], "create_account")
        self.finish(run, self.jobs[0])
        self.assertTrue(self.w.store.get("job", self.jobs[0])["removed_at"])  # A skipped role leaves the tracker; its account stays.
        self.begin(run, self.jobs[1])
        self.assertEqual(self.account(run, self.jobs[1], "sign_in")["password"], created["password"])

    def test_passwords_stay_on_their_own_https_site(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.account(run, self.jobs[0], "create_account")
        for url in ("https://phish.example.test/login", "http://example.wd1.myworkdayjobs.com/login"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.account(run, self.jobs[0], "sign_in", url)

    def test_reset_replaces_only_on_confirmation_and_limits_are_honored(self):
        """The user retains the old login while a staged replacement awaits a clear result."""
        run = self.start()
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "No account is saved"):
            self.account(run, self.jobs[0], "reset_password")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.account(run, self.jobs[0], "create_account", max_length=8)
        created = self.account(run, self.jobs[0], "create_account", max_length=16)
        self.assertEqual(len(created["password"]), 16)
        reset = self.account(run, self.jobs[0], "reset_password")
        self.assertNotEqual(reset["password"], created["password"])
        self.assertNotIn("password", self.account(run, self.jobs[0], "sign_in"))
        accounts = EmployerAccounts(self.w)
        self.assertEqual(accounts.reveal({"id": accounts.listing()[0]["id"]})["password"], created["password"])
        self.call("record_account_outcome", {"run_id": run["id"], "job_id": self.jobs[0], "sign_in_url": SIGN_IN,
                                             "action": "reset_password", "outcome": "confirmed"})
        self.assertEqual(self.account(run, self.jobs[0], "sign_in")["password"], reset["password"])

    def test_no_credentials_without_a_job_in_progress(self):
        run = self.start()
        with self.assertRaisesRegex(ValueError, "begin_job"):
            self.account(run, self.jobs[0], "create_account")
        self.assertEqual(self.w.store.all("employer_account"), [])


class DisciplinaryAnswerTests(HubFixture):
    def ask(self, run, question=QUESTION):
        """Ask for the saved answer to one form question."""
        return self.call("disciplinary_answer", {"run_id": run["id"], "job_id": self.jobs[0], "question": question})

    def test_answer_is_released_only_for_a_matching_question(self):
        profile = self.w.profile()
        profile["preferences"]["disciplinary_action"] = "no"
        self.w.save_profile(profile)
        run = self.start()
        brief = self.begin(run, self.jobs[0])
        self.assertNotIn("disciplinary_action", brief["applicant"]["preferences"])
        self.assertEqual(self.ask(run)["answer"], "no")
        with self.assertRaisesRegex(ValueError, "does not ask"):
            self.ask(run, "Have you ever received any disciplinary action?")

    def test_missing_answer_or_no_job_in_progress_is_refused(self):
        run = self.start()
        with self.assertRaisesRegex(ValueError, "begin_job"):
            self.ask(run)
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "No disciplinary-history answer"):
            self.ask(run)


class OverviewTests(HubFixture):
    def test_overview_shows_the_open_run_and_its_jobs_in_progress(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        overview = self.call("workspace_overview")
        self.assertEqual((overview["open_run"]["id"], overview["open_run"]["in_progress"]), (run["id"], [self.jobs[0]]))
        self.call("end_application_run", {"run_id": run["id"]})
        self.assertIsNone(self.call("workspace_overview")["open_run"])


class TypedCompanyTests(HubFixture):
    job_count = 0

    def test_an_account_saved_under_a_typed_company_can_be_saved_again_under_the_listings_name(self):
        url = "https://careers.example.test/jobs/0"
        job = self.w.add_job({"url": url, "company": "Example", "title": ""})
        details = {"id": job["id"], "account": "alex@example.test", "account_origin": "https://careers.example.test", "password": "synthetic"}
        EmployerAccounts(self.w).save(details)
        self.assertEqual(self.save(0)["job_id"], job["id"])  # The listing says Example Co.
        run = self.start()
        self.assertFalse(self.begin(run, job["id"])["account"]["has_password"])
        ask = {"run_id": run["id"], "job_id": job["id"], "sign_in_url": "https://careers.example.test/login", "action": "sign_in", "max_length": None}
        self.assertEqual(self.call("employer_account", ask)["status"], "missing")
        EmployerAccounts(self.w).save(details)
        self.assertEqual(self.call("employer_account", ask)["password"], "synthetic")
        self.assertEqual(self.save(0)["status"], "existing")  # Reading the same listing again changes nothing.
        self.assertEqual(self.call("employer_account", ask)["password"], "synthetic")
