"""Check the facts and decision rules served to the browser agent using synthetic applicants."""

from hub_fixture import HubFixture


class AnswerRulesTests(HubFixture):
    def setUp(self):
        """Read the same rules as the agent, ignoring Markdown line wrapping."""
        super().setUp()
        self.call("application_rules", {"topic": "workflow"})
        rules = self.call("application_rules", {"topic": "facts"})["rules"]
        self.rules = " ".join(rules.split())

    def test_location_filter_does_not_set_an_office_preference(self):
        """A search in two cities does not tell the agent which office to rank first."""
        run = self.start(locations=["Oakland", "San Jose"])
        self.begin(run, self.jobs[0])
        self.assertIn("Willingness to relocate does not establish a preferred office or ranking", self.rules)
        self.assertIn("leave optional fields blank", self.rules)
        self.assertIn("finish the other fields, then ask the user", self.rules)
        question = "Which office do you prefer? Oakland or San Jose?"
        self.finish(run, self.jobs[0], "needs_input", question)
        self.assertEqual(self.call("read_job", {"job_id": self.jobs[0]})["open_questions"], [question])
        self.assertEqual(self.call("workspace_overview")["open_run"]["remaining_count"], run["limit"])

    def test_highest_education_includes_higher_degrees_in_progress(self):
        """An upcoming graduation counts toward the level, without claiming a degree was earned."""
        self.assertIn("highest level listed in Profile → Education, including degrees in progress, "
                      "regardless of graduation date", self.rules)

    def test_gpa_ranges_use_the_requested_degree_and_scale(self):
        """Each degree keeps its own GPA even when the school is shared."""
        profile = self.w.profile()
        profile["education"] = [
            {"school_id": "one", "institution": "Example University", "degree": degree, "gpa": gpa, "gpa_scale": "4"}
            for degree, gpa in [("BS", "3.74"), ("BA", "3.89")]
        ]
        self.w.save_profile(profile)
        degrees = self.begin(self.start(), self.jobs[0])["applicant"]["education"]
        self.assertEqual([(d["degree"], d["gpa"], d["gpa_scale"]) for d in degrees],
                         [("BS", "3.74", "4"), ("BA", "3.89", "4")])
        self.assertIn("requested degree and scale", self.rules)
        self.assertIn("range containing the actual value", self.rules)
        self.assertIn("Never round up or down", self.rules)

    def test_base_pay_rule_does_not_answer_total_cash(self):
        """The applicant has a base preference but has not provided a total cash target."""
        profile = self.w.profile()
        profile["preferences"]["minimum_salary"] = "72000"
        self.w.save_profile(profile)
        facts = self.begin(self.start(), self.jobs[0])["applicant"]["facts"]
        pay = next(fact for fact in facts if fact["id"] == "application.expected_base_salary")
        self.assertIn("72,000", pay["text"])
        self.assertIn("Exclude bonuses, equity, allowances and total compensation", pay["text"])
        self.assertIn("only for expected base pay. Total cash compensation", self.rules)
