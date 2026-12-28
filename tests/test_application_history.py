"""The tracker answers whether the user applied to an employer before; anything unclear makes the agent ask."""

from applydesk.applicant_answers import company_key
from applydesk.application_history import previous_applications
from applydesk.submission_ledger import attempt_key
from hub_fixture import DESCRIPTION, HubFixture
from workspace_fixture import WorkspaceFixture


class ApplicationHistoryTests(WorkspaceFixture):
    def other(self, company, title="Tester", **changes):
        job = self.w.store.add_job("https://example.test/jobs/" + str(len(self.w.store.all("job"))))
        return self.w.store.job(job["id"], company=company, title=title, **changes)

    def mark(self, job, status):
        job = self.w.store.get("job", job["id"])
        self.w.store.set_board_status({"id": job["id"], "status": status, "previous": job.get("manual_status") or job["status"]})

    def answer(self):
        rows = previous_applications(self.w, self.w.store.get("job", self.job["id"]))
        self.assertEqual([key for key, _ in rows], ["application.previous_applications"])
        return rows[0][1]

    def test_no_application_also_means_no_interview(self):
        self.other("Example", status="needs_review")
        self.other("Example Labs", status="submitted")
        self.assertEqual(self.answer(), "Applied to Example before: no. Interviewed or assessed by Example before: no.")

    def test_sent_applications_count_even_when_removed_or_marked_by_the_user(self):
        self.other("Example, Inc.", "Removed role", status="submitted", removed_at="2026-01-01T00:00:00+00:00")
        # Withdrawn in an older version, which offered Skipped; the row was removed when this version first opened.
        self.other("Example", "Withdrawn role", status="submitted", manual_status="skipped", removed_at="2026-01-01T00:00:00+00:00")
        self.mark(self.other("EXAMPLE", "Marked role"), "submitted")
        answer = self.answer()
        self.assertTrue(answer.startswith("Applied to Example before: yes. "))
        for role in ("Removed role (date not saved)", "Withdrawn role", "Marked role (marked submitted on "):
            self.assertIn(role, answer)
        self.assertIn("the actual date is not saved", answer)
        self.assertNotIn("Interviewed", answer)

    def test_an_application_the_user_sent_still_counts_after_needs_input_unless_they_corrected_it(self):
        own = self.other("Example", "Own role")
        for status, expected in (("submitted", "yes. Own role"), ("needs_review", "yes. Own role"), ("new", "no."),
                                 ("needs_review", "no."), ("submitted", "yes. Own role")):
            self.mark(own, status)
            with self.subTest(status=status):
                self.assertIn("before: " + expected, self.answer())

    def test_a_skipped_mark_in_a_rows_history_does_not_undo_a_submitted_one(self):
        """Skipped can no longer be chosen, but rows once marked with it keep that line in their history."""
        history = [{"at": "2026-01-01T12:00:00+00:00", "message": f"Manually marked {mark}."} for mark in ("Submitted", "Skipped")]
        self.other("Example", "Withdrawn role", history=history, removed_at="2026-02-01T00:00:00+00:00")
        self.assertIn("before: yes. Withdrawn role (marked submitted on ", self.answer())  # Skipped said neither.

    def test_a_typed_company_can_be_corrected_but_a_listings_or_accounts_company_stays(self):
        url = "https://example.test/jobs/own"
        link = self.w.add_job({"url": url, "company": "Exmaple", "title": "Own role"})
        self.mark(link, "submitted")
        self.assertIn("before: no.", self.answer())
        self.w.add_job({"url": url, "company": "Example"})
        self.assertIn("before: yes. Own role", self.answer())
        self.w.store.job(link["id"], employer_account_id="account")
        self.assertEqual(self.w.add_job({"url": url, "company": "Other"})["company"], "Example")

    def test_the_users_correction_comes_first(self):
        for status in ("submitted", "submission_unknown"):
            self.mark(self.other("Example", status=status), "new")
        self.assertIn("before: no.", self.answer())

    def test_unclear_cases_are_uncertain(self):
        unknown = self.other("Example", status="submission_unknown")
        self.assertIn("before: uncertain.", self.answer())
        self.mark(unknown, "new")
        link = self.w.add_job({"url": "https://example.test/jobs/own"})
        self.mark(link, "submitted")
        self.assertIn("has no company (https://example.test/jobs/own)", self.answer())
        self.w.add_job({"url": "https://example.test/jobs/own", "company": "Other Employer", "title": "Tester"})
        self.assertIn("before: no.", self.answer())

    def test_a_link_added_with_its_company_counts_once_marked_submitted(self):
        self.mark(self.w.add_job({"url": "https://example.test/jobs/own", "company": "Example", "title": "Own role"}), "submitted")
        self.assertIn("before: yes. Own role (marked submitted on ", self.answer())

    def test_a_former_employer_is_uncertain(self):
        profile = self.w.profile()
        profile["experiences"] = [{"company": "Example Inc.", "title": "Intern", "start": "2024-05", "end": "2024-08"}]
        self.w.save_profile(profile)
        self.assertIn("uncertain. The user worked there", self.answer())

    def test_unnamed_employer_gives_no_answer(self):
        self.w.store.job(self.job["id"], company="")
        self.assertEqual(previous_applications(self.w, self.w.store.get("job", self.job["id"])), [])

    def test_spellings_of_one_legal_name_match_and_other_names_do_not(self):
        for one, other in (("Ford Motor Company", "Ford Motor"), ("The Boeing Company", "Boeing"), ("Acme,Inc.", "ACME"),
                           ("JPMorgan Chase & Co.", "JPMorgan Chase"), ("Procter & Gamble", "Procter and Gamble"),
                           ("L’Oréal", "L'Oreal"), ("Acme Co., Ltd.", "Acme"), ("Nestlé S.A.", "Nestle"), ("NXP Semiconductors N.V.", "NXP Semiconductors"),
                           ("Bank of America, N.A.", "Bank of America"), ("KPMG LLP", "KPMG"), ("Example, PBC", "Example"), ("Siemens AG", "Siemens")):
            with self.subTest(one=one):
                self.assertEqual(company_key(one), company_key(other))
        for one, other in (("Example Labs", "Example"), ("Ford", "Ford Motor"), ("The Company", "Boeing"), ("ハト", "バト")):
            with self.subTest(one=one):
                self.assertNotEqual(company_key(one), company_key(other))


class FilledFormTests(HubFixture):
    def previous(self, brief):
        return next(fact["text"] for fact in brief["applicant"]["facts"] if fact["id"] == "application.previous_applications")

    def test_begin_job_gives_the_answer_and_a_filled_form_makes_it_uncertain(self):
        run = self.start(mode="fill_only")
        first = self.begin(run, self.jobs[0])
        self.assertIn("before: no.", self.previous(first))
        self.assertNotIn("earlier_form", first)
        self.finish(run, self.jobs[0], "filled", "Ready to submit.")
        self.w.save_profile(self.w.profile())  # Moves the filled row to Needs input.
        self.assertIn("was filled for the user to submit", self.previous(self.begin(run, self.jobs[1])))
        self.finish(run, self.jobs[1], "needs_input", "Which team?")
        self.assertIn("ask whether they sent it", self.begin(run, self.jobs[0])["earlier_form"])
        # The agent's skip removes the row from the tracker, but it does not say whether the filled form was sent.
        self.finish(run, self.jobs[0], "skipped", "The user already sent this form.")
        self.assertTrue(self.w.store.get("job", self.jobs[0])["removed_at"])
        self.assertIn("was filled for the user to submit", self.previous(self.begin(run, self.jobs[1])))

    def test_the_date_is_the_day_of_the_click_even_when_the_run_was_closed_later(self):
        run = self.start(count=2)
        self.submit(run, self.jobs[0])
        key, attempt = attempt_key(self.w.store.get("job", self.jobs[0])), self.w.store.all("submission_attempt")[0]
        self.w.store.put("submission_attempt", key, {**attempt, "started_at": "2026-12-01T20:00:00+00:00", "finished_at": "2026-12-05T20:00:00+00:00"})
        self.assertIn("(2026-12-01)", self.previous(self.begin(run, self.jobs[1])))

    def test_the_answer_uses_the_employer_on_the_saved_listing(self):
        run = self.start(count=2)
        self.w.store.job(self.jobs[0], company="Board label")
        self.submit(run, self.jobs[0])
        self.assertIn("Applied to Example Co before: yes.", self.previous(self.begin(run, self.jobs[1])))

    def test_an_unconfirmed_profile_stops_the_next_job(self):
        run = self.start()
        self.w.save_profile({**self.w.profile(), "confirmed": False})
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            self.begin(run, self.jobs[0])

    def test_read_job_gives_a_saved_listing_and_a_bare_link(self):
        saved = self.call("read_job", {"job_id": self.jobs[0]})
        self.assertEqual((saved["url"], saved["description"], saved["open_questions"]), ("https://careers.example.test/jobs/0", DESCRIPTION, []))
        link = self.w.add_job({"url": "https://careers.example.test/jobs/9"})
        self.assertEqual(self.call("read_job", {"job_id": link["id"]})["url"], "https://careers.example.test/jobs/9")
        self.w.remove_jobs({"ids": [link["id"]]})
        for identity in (link["id"], "missing"):
            with self.assertRaisesRegex(ValueError, "not in the tracker"):
                self.call("read_job", {"job_id": identity})
