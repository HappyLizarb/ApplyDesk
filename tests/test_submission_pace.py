"""Applications are spaced out on each platform and limited per company, whatever the agent asks for."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from hub_fixture import HubFixture
from applydesk.submission_pace import platform

START = datetime(2030, 1, 1, 9, tzinfo=timezone.utc)


class PlatformTests(unittest.TestCase):
    def test_employers_on_one_recruiting_system_share_its_platform(self):
        for url, name in (("https://job-boards.greenhouse.io/example/jobs/1", "greenhouse.io"),
                          ("https://example.test/careers?gh_jid=12", "greenhouse.io"),
                          ("https://jobs.eu.lever.co/example/1", "lever.co"),
                          ("https://jobs.ashbyhq.com/example/1", "ashbyhq.com"),
                          ("https://example.wd1.myworkdayjobs.com/en-US/External/job/1", "myworkdayjobs.com"),
                          ("https://www.example.test/jobs/1", "example.test"),
                          ("https://notgreenhouse.io/jobs/1", "notgreenhouse.io")):
            self.assertEqual(platform({"url": url}), name)
        moved = {"url": "https://www.linkedin.com/jobs/view/1", "recommendation_source": {"employer_url": "https://jobs.lever.co/example/1"}}
        self.assertEqual(platform(moved), "lever.co")


class PaceTests(HubFixture):
    def setUp(self):
        """Run on a clock the test moves, starting well after the fixture's own records."""
        super().setUp()
        self.at(0)

    def at(self, minutes):
        """Set the time of every following submission check and record."""
        for target in ("submission_pace", "submission_ledger"):
            clock = patch(f"applydesk.{target}.now", return_value=(START + timedelta(minutes=minutes)).isoformat())
            clock.start()
            self.addCleanup(clock.stop)

    def listing(self, index, company, host="job-boards.greenhouse.io"):
        """Save one listing on a chosen platform."""
        return self.save(index, url=f"https://{host}/{company.lower().replace(' ', '')}/jobs/{index}", company=company)["job_id"]

    def test_overview_shows_platform_waits_before_selection_without_reordering_or_starting_a_job(self):
        """A submitted job still affects timing after removal, while another platform stays available."""
        first = self.listing(11, "First Co")
        second = self.save(12, url="https://second.test/careers?gh_jid=12", company="Second Co")["job_id"]
        third = self.listing(13, "Third Co", "jobs.lever.co")
        run = self.start(count=3)
        self.submit(run, first)
        self.w.remove_jobs({"ids": [first]})
        self.at(3)
        with patch.object(self.w.store, "all", wraps=self.w.store.all) as reads:
            overview = self.call("workspace_overview")
        self.assertEqual(sum(args == ("submission_attempt",) for args, _ in reads.call_args_list), 1)
        by_id = {row["id"]: row for row in overview["jobs"]}
        self.assertNotIn(first, by_id)
        self.assertLess(list(by_id).index(second), list(by_id).index(third))
        self.assertEqual(by_id[second]["pace"], {"platform": "greenhouse.io", "seconds_until_submission_allowed": 300})
        self.assertEqual(by_id[third]["pace"], {"platform": "lever.co", "seconds_until_submission_allowed": 0})
        self.assertEqual(overview["open_run"]["in_progress"], [])
        self.assertEqual(overview["open_run"]["remaining_count"], 2)
        self.assertEqual(self.begin(run, second)["pace"], by_id[second]["pace"])
        with self.assertRaisesRegex(ValueError, "Wait 300 seconds"):
            self.reserve(run, second)

    def test_fill_only_overview_omits_timing_and_keeps_the_active_draft(self):
        """Time limits for submission never hold up a fill-only request."""
        first, second = self.listing(11, "First Co"), self.listing(12, "Second Co")
        self.submit(self.start(count=1), first)
        before = self.call("workspace_overview")
        self.assertIsNone(before["open_run"])
        hint = next(row["pace"] for row in before["jobs"] if row["id"] == second)
        self.assertEqual(hint["seconds_until_submission_allowed"], 480)
        run = self.start(count=1, mode="fill_only")
        self.begin(run, second)
        overview = self.call("workspace_overview")
        self.assertTrue(all("pace" not in row for row in overview["jobs"]))
        self.assertEqual(overview["open_run"]["in_progress"], [second])
        self.assertEqual(self.finish(run, second, "filled", "Draft complete.")["run"]["filled_count"], 1)

    def test_a_platform_takes_one_application_every_eight_minutes(self):
        first, second, elsewhere = self.listing(11, "First Co"), self.listing(12, "Second Co"), self.listing(13, "Third Co", "jobs.lever.co")
        run = self.start(count=3)
        self.submit(run, first)
        self.at(3)
        brief = self.begin(run, second)
        self.assertEqual(brief["pace"], {"platform": "greenhouse.io", "seconds_until_submission_allowed": 300})
        with self.assertRaisesRegex(ValueError, "greenhouse.io was less than 8 minutes ago. Wait 300 seconds"):
            self.reserve(run, second)
        self.assertEqual(self.w.store.get("job", second)["status"], "preparing")
        self.finish(run, second, "needs_input", "Waiting for the platform.")
        self.assertEqual(self.submit(run, elsewhere)["status"], "submitted")
        self.at(8)
        self.assertEqual(self.submit(run, second)["status"], "submitted")

    def test_a_refused_form_can_be_fixed_and_sent_without_the_wait(self):
        run = self.start(count=1)
        self.begin(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        self.record(run, self.jobs[0], "not_sent", "Phone number is required.")
        self.reserve(run, self.jobs[0])
        self.assertEqual(self.record(run, self.jobs[0])["status"], "submitted")

    def test_a_clock_moved_back_never_blocks_a_platform_for_longer(self):
        first, second = self.listing(11, "First Co"), self.listing(12, "Second Co")
        run = self.start()
        self.submit(run, first)
        self.at(-600)
        self.assertEqual(self.begin(run, second)["pace"]["seconds_until_submission_allowed"], 480)

    def test_a_company_has_at_most_two_standing_applications(self):
        first, second, third = (self.listing(index, company, f"site{index}.example.test")
                                for index, company in ((11, "Sample"), (12, "Sample, Inc."), (13, "SAMPLE Corp")))
        run = self.start(count=3)
        self.submit(run, first)
        self.begin(run, second)
        self.reserve(run, second)
        self.record(run, second, "unknown", "")
        with self.assertRaisesRegex(ValueError, "2 standing applications; the limit is 2"):
            self.begin(run, third)
        self.begin(run, self.jobs[0])  # Another company stays open, and the refused job does not hold the run.
        self.finish(run, self.jobs[0])
        self.w.remove_jobs({"ids": [first]})  # An application stops counting once the user removes it.
        self.assertEqual(self.submit(run, third)["status"], "submitted")

    def test_the_limit_follows_the_employer_on_the_listing(self):
        jobs = [self.listing(index, "Sample", f"site{index}.example.test") for index in (11, 12, 13)]
        for job in jobs[:2]:  # As rows from earlier versions can be labelled.
            self.w.store.job(job, company="SMPL board", status="submitted")
        with self.assertRaisesRegex(ValueError, "Sample already has 2 standing applications"):
            self.begin(self.start(), jobs[2])

    def test_applications_the_user_sent_count_and_fill_only_runs_are_not_limited(self):
        jobs = [self.listing(index, "Sample", f"site{index}.example.test") for index in (11, 12, 13)]
        for job in jobs[:2]:
            self.w.store.set_board_status({"id": job, "status": "submitted", "previous": self.w.store.get("job", job)["status"]})
        run = self.start()
        with self.assertRaisesRegex(ValueError, "standing applications"):
            self.begin(run, jobs[2])
        self.call("end_application_run", {"run_id": run["id"]})
        self.begin(self.start(mode="fill_only"), jobs[2])


if __name__ == "__main__":
    unittest.main()
