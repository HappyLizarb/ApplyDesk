"""Answers for one employer stay scoped to it, and the disciplinary answer reaches only its own question."""

import hashlib
import unittest
from datetime import date

from applydesk.applicant_answers import disciplinary_answer, employer_answers, job_profile
from applydesk.application_terms import disciplinary_question
from applydesk.profile import empty_profile


class ProfileAnswerScopeTests(unittest.TestCase):
    question = "Have you ever been terminated or asked to resign from a job or academic institution?"
    identity = "preferences.disciplinary_action"

    def profile(self, answer="yes"):
        profile = empty_profile()
        profile.update(confirmed=True, facts=[{"id": self.identity, "text": answer, "kind": "disclosure", "confirmed": True}])
        profile["preferences"].update(relative_companies=["Other Employer", "Example, Inc."], disciplinary_action=answer)
        profile["experiences"] = [{"company": "Example, Inc."}, {"company": "Other Employer"}]
        return profile

    def test_company_answers_use_whole_names_and_current_posting(self):
        profile = self.profile()
        for company, result in (("Example", "yes."), ("Example Labs", "no.")):
            answers = {fact["id"]: fact["text"] for fact in job_profile(profile, {"company": company})["facts"]}
            for key in ("application.employment_history", "application.relative_affiliation"):
                self.assertTrue(answers[key].endswith(result))
                self.assertNotIn("Other Employer", answers[key])
        url = "https://jobs.example.test/openings/14"
        description = "Example Corporation is hiring an Engineer. Recruitment handled by Other Employer."
        source = {"url": url, "company": "Example Corporation", "title": "Engineer", "description": description,
                  "description_sha256": hashlib.sha256(description.encode()).hexdigest(), "complete": True, "captured_at": "2026-11-22"}
        job = {"url": url, "company": "EXCO", "title": "Engineer", "public_source": source}
        self.assertEqual([value for _, value in employer_answers(profile, job)],
                         ["Relative affiliated with Example Corporation: yes.", "Referred by an employee of Example Corporation: no.", "Listed employment at Example Corporation: yes."])
        profile["experiences"] = [{"company": "Other Employer"}]
        profile["preferences"]["relative_companies"] = ["Other Employer"]
        recruiter = dict(job, company="Other Employer", url="https://board.example/jobs/15", recommendation_source={"employer_url": url})
        self.assertEqual([value for _, value in employer_answers(profile, recruiter)],
                         ["Relative affiliated with Example Corporation: no.", "Referred by an employee of Example Corporation: no.", "Listed employment at Example Corporation: no."])
        for unbound in (dict(job, url=url + "9"), dict(job, public_source=dict(source, description="changed")), dict(job, public_source="legacy")):
            self.assertFalse(employer_answers(profile, unbound))
        profile["experiences"] = []
        profile["preferences"]["relative_companies"] = []
        self.assertEqual(dict(employer_answers(profile, {"company": "Example"})),
                         {"application.relative_affiliation": "Relative affiliated with Example: no.",
                          "application.referral": "Referred by an employee of Example: no."})
        self.assertFalse(employer_answers({**profile, "confirmed": False}, {"company": "Example"}))

    def test_referral_reaches_only_its_own_company(self):
        profile = self.profile()
        profile["referrals"] = [{"company": "Other Employer", "referrer": "Pat Test", "email": "pat@example.test"},
                                {"company": "Example, Inc.", "referrer": "Sam Test", "email": "sam@example.test"}]
        context = job_profile(profile, {"company": "Example"})
        answers = {fact["id"]: fact["text"] for fact in context["facts"]}
        self.assertEqual(answers["application.referral"], "Referred by an employee of Example: yes. referrer: Sam Test; referrer's email: sam@example.test.")
        self.assertNotIn("Pat Test", str(context))
        self.assertNotIn("referrals", context)

    def test_unlisted_pay_uses_the_saved_minimum_or_asks(self):
        profile = self.profile()
        text = lambda: next(fact["text"] for fact in job_profile(profile, {"company": "Example"})["facts"] if fact["kind"] == "salary_preference")
        self.assertIn("ask the user", text())
        profile["preferences"]["minimum_salary"] = "104000"
        self.assertIn("104,000 US dollars annually", text())
        self.assertIn("8,666.67 monthly or 50.00 hourly", text())
        profile["preferences"]["minimum_salary_currency"] = "GBP"
        self.assertIn("104,000 British pounds annually", text())

    def test_job_start_gives_today_and_keeps_private_answers_out(self):
        profile = self.profile()
        context = job_profile(profile, {"company": "Example"})
        dates = [fact for fact in context["facts"] if fact["kind"] == "application_date"]
        self.assertEqual([fact["id"] for fact in dates], ["application.signing_date." + date.today().isoformat()])
        self.assertIn(date.today().strftime("%m/%d/%Y"), dates[0]["text"])
        self.assertNotIn("relative_companies", context["preferences"])
        self.assertNotIn("disciplinary_action", context["preferences"])
        self.assertFalse(any(fact["id"] == self.identity for fact in context["facts"]))
        self.assertEqual(profile["facts"], [{"id": self.identity, "text": "yes", "kind": "disclosure", "confirmed": True}])

    def test_disclosure_reaches_only_its_own_question(self):
        unrelated = ("Have you ever been dismissed from jury duty?", "Have you ever been terminated from a gym membership?",
                     "Have you ever supervised an employee who was asked to resign?",
                     "Have you ever been fired from a job for misconduct?")
        self.assertEqual(disciplinary_answer(self.profile(), self.question)["answer"], "yes")
        # Where it happened travels with a Yes only when the user chose it, and never into the job's other answers.
        self.assertNotIn("applies_to", disciplinary_answer(self.profile(), self.question))
        chosen = self.profile()
        chosen["preferences"]["disciplinary_kind"] = "workplace"
        self.assertEqual(disciplinary_answer(chosen, self.question)["applies_to"], "workplace")
        self.assertNotIn("disciplinary_kind", job_profile(chosen, {"company": "Example"})["preferences"])
        for wording in unrelated:
            with self.subTest(wording=wording), self.assertRaisesRegex(ValueError, "does not ask"):
                disciplinary_answer(self.profile(), wording)

    def test_compound_disclosure_preserves_scope_of_both_yes_and_no(self):
        cases = ((self.question, True, True),
                 ("Were you asked to resign or terminated from any academic institution or job?", True, True),
                 ("Terminated or asked to resign from any job/academic institution?", True, True),
                 ("In the last five years, have you ever been terminated or asked to resign from a job or school?", False, False),
                 ("Have you ever been terminated from a job?", False, True),
                 ("Have you ever been asked to resign from a school?", False, True),
                 ("Have you ever been terminated or asked to resign from any job?", False, True),
                 ("Have you ever been terminated or asked to resign from any job or school for cause?", False, True),
                 ("Have you ever been terminated or asked to resign from any job or school in the last 3 years?", False, True),
                 ("Have you ever been terminated or asked to resign from a job at Example?", False, False),
                 # The user's No also covers involuntary termination and convictions; a Yes names neither.
                 ("Have you ever been involuntarily terminated from a previous employer?", False, True),
                 ("Have you ever been convicted of a felony?", False, True),
                 ("Have you ever been convicted of a misdemeanor?", False, True),
                 ("Have you ever been convicted of a felony or misdemeanor?", False, True),
                 ("Have you ever been arrested?", False, False),
                 ("Have you ever been convicted of a traffic violation?", False, False),
                 ("Have you ever received any disciplinary action?", False, False),
                 ("Have you ever been disciplined at a school?", False, False),
                 ("Have you ever been terminated or warned at any job or school?", False, False))
        for question, yes, no in cases:
            for answer, allowed in (("yes", yes), ("no", no)):
                with self.subTest(question=question, answer=answer):
                    self.assertEqual(disciplinary_question(question, answer), allowed)
