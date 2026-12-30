"""Runs, jobs and the submission ledger, driven through the hub tools as the agent drives them."""

import hashlib
import uuid
from pathlib import Path

from hub_fixture import CONFIRMATION, HubFixture
from applydesk.hub_jobs import ENDED_EARLY, OUTCOMES
from applydesk.agent_engine import AgentEngine
from applydesk.hub_runs import HubRuns, JOB_IN_PROGRESS, USER_QUIT
from applydesk.submission_ledger import attempt_key, reserve_submission
from applydesk.tool_catalog import JOB_OUTCOMES


class RunSettingsTests(HubFixture):
    def test_run_needs_a_count_a_known_mode_and_sensible_locations(self):
        for settings in ({"count": None}, {"count": 0}, {"count": 1.5}, {"mode": "auto"},
                         {"locations": ["Anywhere", "San Jose"]}, {"locations": ["A", "a"]},
                         {"locations": [str(n) for n in range(11)]}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.start(**{"count": 2, **settings})
        self.assertEqual(self.w.store.all("application_run"), [])

    def test_run_records_the_request_and_unrestricted_locations(self):
        run = self.start(count=3)
        self.assertEqual((run["mode"], run["limit"], run["remaining_count"]), ("submit", 3, 3))
        self.assertEqual((run["request"], run["locations"], run["status"]), ("Hardware roles in the Bay Area", ["Anywhere"], "running"))
        self.assertEqual(self.start(locations=["San Jose", "Remote"])["locations"], ["San Jose", "Remote"])

    def test_unconfirmed_profile_refuses_a_run(self):
        profile = self.w.profile()
        profile["confirmed"] = False
        self.w.save_profile(profile)
        with self.assertRaisesRegex(ValueError, "Confirm your profile"):
            self.start()

    def test_job_outcomes_match_the_catalog(self):
        self.assertEqual(list(OUTCOMES), JOB_OUTCOMES)


class BeginJobTests(HubFixture):
    def test_brief_gives_listing_resume_file_and_form_answers(self):
        brief = self.begin(self.start(), self.jobs[0])
        resume = brief["resume"]
        self.assertEqual(hashlib.sha256(Path(resume["path"]).read_bytes()).hexdigest(), resume["sha256"])
        self.assertEqual((resume["document_id"], resume["category"]), ("resume", "General"))
        # A copy staged in this job's own folder under the user's own file name, never the stored original.
        self.assertEqual((Path(resume["path"]).name, Path(resume["path"]).parent.parent),
                         (resume["filename"], self.w.staging.root / self.jobs[0]))
        self.assertEqual(brief["transcripts"], [])
        self.assertEqual(brief["job"]["company"], "Example Co")
        self.assertIn("Required: Python.", brief["job"]["description"])
        applicant = brief["applicant"]
        self.assertEqual(applicant["preferences"]["disability"], "yes")
        self.assertNotIn("relative_companies", applicant["preferences"])
        facts = {fact["id"] for fact in applicant["facts"]}
        self.assertTrue({"application.relative_affiliation", "application.expected_base_salary"} <= facts)
        self.assertEqual(self.w.store.get("job", self.jobs[0])["status"], "preparing")

    def test_only_saved_listings_and_one_job_per_company_at_a_time(self):
        run = self.start()
        with self.assertRaisesRegex(ValueError, "can't be applied"):
            self.begin(run, self.job["id"])  # The fixture's hand-added row has no saved listing.
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "already in progress"):
            self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "Another job at Example Co is in progress"):
            self.begin(run, self.jobs[1])  # The two would share one employer account and its sign-in.
        self.finish(run, self.jobs[0])
        self.assertEqual(self.begin(run, self.jobs[1])["job"]["job_id"], self.jobs[1])

    def test_resume_must_be_unchanged_since_the_run_started(self):
        run = self.start()
        record, content = self.w.docs.get("resume"), b"edited resume"
        self.w.docs.asset(record["source_path"]).write_bytes(content)
        with self.assertRaisesRegex(ValueError, "resume changed"):
            self.begin(run, self.jobs[0])
        digest = hashlib.sha256(content).hexdigest()  # A record rewritten to match the edit still fails the run's own pin.
        self.w.docs._save({**record, "source_sha256": digest, "sha256": digest})
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.begin(run, self.jobs[0])
        self.document("later", "resume")
        self.w.resumes.add("later")
        with self.assertRaisesRegex(ValueError, "when the run started"):
            self.begin(run, self.jobs[0], resume_id="later")

    def test_a_resume_without_a_job_type_is_general_purpose(self):
        self.document("blank", "resume")
        self.w.resumes.add("blank")
        resume = self.begin(self.start(), self.jobs[0], resume_id="blank")["resume"]
        self.assertEqual((resume["document_id"], resume["category"]), ("blank", "General"))

    def test_runs_belong_to_the_session_that_started_them(self):
        run, other = self.start(), uuid.uuid4().hex
        with self.assertRaisesRegex(ValueError, "earlier agent session"):
            self.begin(run, self.jobs[0], session=other)
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
            self.start(session=other)


class SeveralJobsTests(HubFixture):
    """Up to five forms are filled at once, at different companies; each keeps its own files and ends on its own."""
    job_count = 0

    def others(self, count):
        """Saved listings at as many companies, each on its own site, so neither the company nor the platform wait ties them."""
        return [self.save(index, company=f"Company {index}", url=f"https://jobs{index}.example.test/role")["job_id"]
                for index in range(count)]

    def test_five_jobs_are_in_progress_at_once_and_a_sixth_waits(self):
        jobs, run = self.others(6), self.start(count=6)
        briefs = [self.begin(run, job_id) for job_id in jobs[:5]]
        self.assertEqual(self.call("workspace_overview")["open_run"]["in_progress"], jobs[:5])
        # Each job has its own copy of the one resume, in the job's own folder.
        paths = [Path(brief["resume"]["path"]) for brief in briefs]
        self.assertEqual([path.parent.parent for path in paths], [self.w.staging.root / job_id for job_id in jobs[:5]])
        with self.assertRaisesRegex(ValueError, "5 jobs are in progress"):
            self.begin(run, jobs[5])
        self.finish(run, jobs[0])
        self.assertEqual([path.is_file() for path in paths], [False, True, True, True, True])  # Only the ended job's copy goes.
        self.assertEqual(self.begin(run, jobs[5])["job"]["job_id"], jobs[5])

    def test_jobs_in_progress_never_exceed_what_the_runs_count_has_left(self):
        jobs, run = self.others(3), self.start(count=2)
        self.begin(run, jobs[0])
        self.begin(run, jobs[1])
        with self.assertRaisesRegex(ValueError, "use the rest of this run's count"):
            self.begin(run, jobs[2])
        self.finish(run, jobs[0])  # A skipped job gives its place back.
        self.begin(run, jobs[2])
        self.reserve(run, jobs[1])
        self.record(run, jobs[1])
        with self.assertRaisesRegex(ValueError, "use the rest of this run's count"):
            self.begin(run, self.others(4)[3])
        self.reserve(run, jobs[2])
        self.assertEqual(self.record(run, jobs[2])["run"]["status"], "complete")

    def test_one_submission_is_reserved_at_a_time(self):
        jobs, run = self.others(2), self.start()
        for job_id in jobs:
            self.begin(run, job_id)
        self.reserve(run, jobs[0])
        with self.assertRaisesRegex(ValueError, "reserved for another job"):
            self.reserve(run, jobs[1])
        self.assertEqual(self.w.store.get("job", jobs[1])["status"], "preparing")
        self.record(run, jobs[0])
        self.reserve(run, jobs[1])
        self.assertEqual(self.record(run, jobs[1])["run"]["submitted_count"], 2)

    def test_a_profile_change_needs_a_refresh_of_each_job(self):
        jobs, run = self.others(2), self.start()
        for job_id in jobs:
            self.begin(run, job_id)
        profile = self.w.profile()
        profile["identity"]["city"] = "Oakland"
        self.w.save_profile(profile)
        self.call("refresh_job", {"run_id": run["id"], "job_id": jobs[0]})
        with self.assertRaisesRegex(ValueError, "refresh_job"):
            self.reserve(run, jobs[1])
        self.reserve(run, jobs[0])

    def test_ending_the_run_closes_every_job_in_progress(self):
        jobs, run = self.others(3), self.start(count=3)
        for job_id in jobs:
            self.begin(run, job_id)
        self.reserve(run, jobs[2])
        ended = self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual([(item["job_id"], item["submission_status"], item["receipt_confirmed"]) for item in ended["interrupted_jobs"]],
                         [(jobs[0], "not_attempted", False), (jobs[1], "not_attempted", False), (jobs[2], "submission_unknown", False)])
        self.assertEqual([ended[key + "_count"] for key in ("attempted", "uncertain", "submitted", "remaining")], [1, 1, 0, 2])
        self.assertEqual([self.w.store.get("job", job_id)["status"] for job_id in jobs],
                         ["needs_review", "needs_review", "submission_unknown"])
        self.assertEqual((ended["in_progress"], self.w.staging.root.exists()), ([], False))


class SubmissionTests(HubFixture):
    def test_confirmed_submission_is_recorded_once_and_never_repeated(self):
        run = self.start()
        result = self.submit(run, self.jobs[0])
        self.assertEqual((result["status"], result["run"]["submitted_count"]), ("submitted", 1))
        attempt = self.w.store.get("submission_attempt", attempt_key(self.w.store.get("job", self.jobs[0])))
        self.assertEqual(attempt["receipt"], {"confirmed": True, "quote": CONFIRMATION, "reported_by": "agent"})
        with self.assertRaisesRegex(ValueError, "can't be applied"):
            self.begin(run, self.jobs[0])

    def test_submit_needs_a_reservation_and_a_quote(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "Reserve it before"):
            self.record(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        with self.assertRaises(ValueError):
            self.record(run, self.jobs[0], quote=" ")
        with self.assertRaisesRegex(ValueError, "record_submission"):
            self.finish(run, self.jobs[0])

    def test_count_caps_submissions_and_completes_the_run(self):
        run = self.start(count=1)
        self.assertEqual(self.submit(run, self.jobs[0])["run"]["status"], "complete")
        with self.assertRaisesRegex(ValueError, "not open"):
            self.begin(run, self.jobs[1])

    def test_ledger_itself_refuses_past_the_count(self):
        run = self.start(count=1)
        self.submit(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "count is used up"):
            reserve_submission(self.w, self.w.store.get("application_run", run["id"]), self.w.store.get("job", self.jobs[1]))

    def test_visible_form_error_releases_the_slot_for_one_more_try(self):
        run = self.start(count=1)
        self.begin(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        released = self.record(run, self.jobs[0], "not_sent", "Phone number is required.")
        self.assertEqual(released["status"], "needs_review")
        self.assertEqual(self.w.store.get("job", self.jobs[0])["exceptions"], released["issues"])
        self.assertEqual(len(self.w.store.all("unissued_submission")), 1)
        self.reserve(run, self.jobs[0])
        self.assertEqual(self.record(run, self.jobs[0])["run"]["status"], "complete")

    def test_unknown_outcome_spends_the_slot_and_blocks_retries(self):
        run = self.start(count=2)
        self.begin(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        result = self.record(run, self.jobs[0], "unknown", "")
        self.assertEqual((result["status"], result["run"]["remaining_count"]), ("submission_unknown", 1))
        with self.assertRaisesRegex(ValueError, "can't be applied"):
            self.begin(self.start(), self.jobs[0])

    def test_fill_only_runs_never_submit_and_count_filled_forms(self):
        run = self.start(count=1, mode="fill_only")
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "fill-only"):
            self.reserve(run, self.jobs[0])
        result = self.finish(run, self.jobs[0], "filled", "All fields complete; left open for review.")
        self.assertEqual((result["run"]["status"], result["run"]["filled_count"]), ("complete", 1))
        self.assertEqual(self.w.store.get("job", self.jobs[0])["status"], "manual_review")

    def test_filled_is_refused_in_a_submit_run(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "fill-only"):
            self.finish(run, self.jobs[0], "filled", "Done.")


class SkippedJobTests(HubFixture):
    def test_a_skipped_job_leaves_the_tracker_and_is_never_saved_or_begun_again(self):
        run, note = self.start(), "Requires five years of experience."
        self.begin(run, self.jobs[0])
        result = self.finish(run, self.jobs[0], "skipped", note)
        # The agent's reply and the run's record of the job are what they were before skipped jobs were removed.
        self.assertEqual(set(result), {"job_id", "status", "run"})
        self.assertEqual((result["job_id"], result["status"], result["run"]["in_progress"]), (self.jobs[0], "skipped", []))
        self.assertEqual(result["run"]["results"], [{"job_id": self.jobs[0], "status": "skipped", "note": note}])
        self.assertEqual(self.w.store.get("application_run", run["id"])["results"], result["run"]["results"])
        row = self.w.store.get("job", self.jobs[0])
        self.assertTrue(row["removed_at"])
        self.assertEqual((row["status"], row["exceptions"], row["history"][-1]["message"]), ("skipped", [], note))
        for shown in (self.w.state()["jobs"], self.call("workspace_overview")["jobs"]):
            self.assertEqual([job["id"] for job in shown if job["id"] in self.jobs], [self.jobs[1]])
        self.assertEqual(self.save(0), {"status": "excluded", "job_id": self.jobs[0]})
        with self.assertRaisesRegex(ValueError, "can't be applied to: it is removed"):
            self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, "not in the tracker"):
            self.call("read_job", {"job_id": self.jobs[0]})
        self.assertEqual(self.begin(run, self.jobs[1])["job"]["job_id"], self.jobs[1])  # The run carries on.

    def test_add_link_brings_a_skipped_job_back_as_not_started(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.finish(run, self.jobs[0])
        restored = self.w.add_job({"url": "https://careers.example.test/jobs/0"})
        self.assertEqual((restored["id"], restored["status"], restored["removed_at"]), (self.jobs[0], "new", None))
        shown = next(job for job in self.call("workspace_overview")["jobs"] if job["id"] == self.jobs[0])
        self.assertEqual((shown["status"], shown["manually_set"]), ("new", False))
        self.assertEqual(self.save(0)["status"], "existing")
        self.assertEqual(self.begin(run, self.jobs[0])["job"]["job_id"], self.jobs[0])

    def test_a_job_that_needs_input_or_was_filled_stays_in_the_tracker(self):
        run = self.start(mode="fill_only")
        for job_id, outcome in zip(self.jobs, ("needs_input", "filled")):
            self.begin(run, job_id)
            self.finish(run, job_id, outcome, "Left for the user.")
            self.assertNotIn("removed_at", self.w.store.get("job", job_id))
        self.assertEqual(len(self.w.state()["jobs"]), 3)


class EndAndRecoveryTests(HubFixture):
    def test_ending_mid_job_needs_input_and_a_reserved_click_becomes_uncertain(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        ended = self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual((ended["status"], ended["interrupted_jobs"][0]["submission_status"]), ("ended", "not_attempted"))
        self.assertEqual(self.w.store.get("job", self.jobs[0])["status"], "needs_review")
        run = self.start()
        self.begin(run, self.jobs[1])
        self.reserve(run, self.jobs[1])
        self.call("end_application_run", {"run_id": run["id"]}, session=uuid.uuid4().hex)
        self.assertEqual(self.w.store.get("job", self.jobs[1])["status"], "submission_unknown")

    def test_restart_interrupts_the_open_run_and_keeps_an_in_flight_click_uncertain(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        HubRuns(self.w.agent)  # What ApplyDesk builds at startup.
        self.assertEqual(self.w.store.get("application_run", run["id"])["status"], "interrupted")
        self.assertEqual(self.w.store.get("job", self.jobs[0])["status"], "submission_unknown")

    def test_restart_ends_work_in_progress_but_keeps_filled_forms(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.w.store.job(self.job["id"], status="preparing")  # Left mid-application by an earlier version, with no run.
        self.w.store.job(self.jobs[1], status="manual_review")
        HubRuns(self.w.agent)
        for job_id in (self.jobs[0], self.job["id"]):
            row = self.w.store.get("job", job_id)
            self.assertEqual((row["status"], row["exceptions"]), ("needs_review", [ENDED_EARLY]))
        self.assertEqual(self.w.store.get("job", self.jobs[1])["status"], "manual_review")
        saved = self.w.store.get("application_run", run["id"])
        self.assertEqual((saved["in_progress"], [item["job_id"] for item in saved["interrupted_jobs"]]), ({}, [self.jobs[0]]))

    def test_quitting_ends_the_run_and_the_agent_must_ask_before_another(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        self.reserve(run, self.jobs[0])
        self.assertTrue(self.w.state()["run_open"])
        self.w.agent.quit()  # What the window's Quit button calls.
        self.assertFalse(self.w.state()["run_open"])
        self.assertEqual(self.w.store.get("application_run", run["id"])["status"], "quit")
        self.assertEqual(self.w.store.get("job", self.jobs[0])["status"], "submission_unknown")
        self.w.agent = AgentEngine(self.w)  # The background restart on the agent's next call.
        with self.assertRaisesRegex(ValueError, USER_QUIT):
            self.begin(run, self.jobs[1])
        with self.assertRaisesRegex(ValueError, USER_QUIT):
            self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual(self.start()["status"], "running")  # After the user agrees in chat.

    def test_removing_jobs_waits_for_the_job_in_progress(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
            self.w.remove_jobs({"ids": [self.jobs[1]]})
        self.finish(run, self.jobs[0])
        self.w.remove_jobs({"ids": [self.jobs[1]]})
        self.assertTrue(self.w.store.get("job", self.jobs[1])["removed_at"])
