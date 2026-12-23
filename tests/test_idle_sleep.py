"""The Mac stays awake while an application run is open, without launching caffeinate in tests."""

import os
import subprocess
import unittest
from unittest.mock import Mock, patch

from applydesk.idle_sleep import IdleSleepGuard
from hub_fixture import HubFixture


class IdleSleepGuardTests(unittest.TestCase):
    def test_one_process_bound_assertion_starts_and_stops_once(self):
        """Repeated requests keep a single caffeinate tied to ApplyDesk's own process."""
        guard = IdleSleepGuard()
        with patch("applydesk.idle_sleep.sys.platform", "darwin"), patch("applydesk.idle_sleep.subprocess.Popen") as launch:
            guard.keep_awake(True)
            guard.keep_awake(True)
            launch.assert_called_once_with(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL)
            guard.keep_awake(False)
            guard.keep_awake(False)
        launch.return_value.kill.assert_called_once()
        launch.return_value.wait.assert_called_once()
        self.assertIsNone(guard.assertion)

    def test_other_platforms_never_launch_caffeinate(self):
        guard = IdleSleepGuard()
        with patch("applydesk.idle_sleep.sys.platform", "linux"), patch("applydesk.idle_sleep.subprocess.Popen") as launch:
            guard.keep_awake(True)
            guard.keep_awake(False)
        launch.assert_not_called()


class RunSleepTests(HubFixture):
    """Follow the guard through agent runs; a mock stands in for caffeinate."""

    def setUp(self):
        super().setUp()
        self.awake = self.w.agent.runs.awake = Mock()

    def kept_awake(self):
        """The guard's latest requested state."""
        return self.awake.keep_awake.call_args.args[0]

    def test_mac_stays_awake_between_jobs_until_the_run_completes(self):
        other_site = self.save(5, url="https://careers.other.test/jobs/5")["job_id"]  # No wait between platforms.
        run = self.start(count=2)
        self.assertTrue(self.kept_awake())
        self.assertEqual(self.submit(run, self.jobs[0])["run"]["status"], "running")
        self.assertTrue(self.kept_awake())
        self.assertEqual(self.submit(run, other_site)["run"]["status"], "complete")
        self.assertFalse(self.kept_awake())

    def test_ending_the_run_or_quitting_releases_the_mac(self):
        run = self.start()
        self.call("end_application_run", {"run_id": run["id"]})
        self.assertFalse(self.kept_awake())
        self.start()
        self.assertTrue(self.kept_awake())
        self.w.agent.close()
        self.assertFalse(self.kept_awake())


if __name__ == "__main__":
    unittest.main()
