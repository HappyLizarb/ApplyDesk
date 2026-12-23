"""The Accounts page lists accounts without passwords and handles one password only on request."""

import json

from agent_server_helpers import AgentServerFixture


class AccountsPageTests(AgentServerFixture):
    def setUp(self):
        """One saved account shared by a synthetic job."""
        super().setUp()
        job = self.workspace.store.add_job("https://careers.example.com/jobs/1")
        self.workspace.store.job(job["id"], company="Example Employer")
        self.job = job["id"]
        self.assertEqual(self.post("job/account", {"id": self.job, "account": "a@example.test", "password": "synthetic-one",
                                                   "account_origin": "https://careers.example.com"})[0], 200)
        self.account = self.workspace.state()["employer_accounts"][0]

    def post(self, path, data, **headers):
        return self.window("POST", "/api/" + path, data, **headers)

    def test_state_lists_accounts_without_passwords(self):
        self.assertEqual(set(self.account), {"id", "company", "account", "origin", "has_password", "changed_at"})
        self.assertTrue(self.account["has_password"])
        self.assertNotIn("synthetic-one", json.dumps(self.workspace.state()))

    def test_a_password_is_returned_only_to_the_apps_own_window(self):
        self.assertEqual(self.post("account/password", {"id": self.account["id"]}), (200, {"password": "synthetic-one"}))
        for headers in ({"Cookie": ""}, {"Cookie": "applydesk=incorrect"}, {"Origin": "https://example.com"}, {"X-ApplyDesk": ""}):
            status, value = self.post("account/password", {"id": self.account["id"]}, **headers)
            self.assertEqual(status, 403)
            self.assertNotIn("password", value)
        self.assertEqual(self.post("account/password", {"id": "missing"})[0], 400)

    def test_edits_keep_a_blank_password_and_reach_related_jobs(self):
        edit = {"id": self.account["id"], "account": "new@example.test", "password": ""}
        self.assertEqual(self.post("account/save", edit)[0], 200)
        self.assertEqual(self.workspace.store.get("job", self.job)["account"], "new@example.test")
        self.assertEqual(self.post("account/password", {"id": self.account["id"]})[1]["password"], "synthetic-one")
        self.assertEqual(self.post("account/save", {**edit, "password": "synthetic-two"})[0], 200)
        self.assertEqual(self.post("account/password", {"id": self.account["id"]})[1]["password"], "synthetic-two")
        self.assertEqual(self.post("account/save", {**edit, "account": " "})[0], 400)
