"""Workspace and HTTP boundaries exercised without real accounts or API keys."""

import base64
import json
import time
import unittest
from unittest.mock import patch

from agent_server_helpers import AgentServerFixture
from applydesk.profile import empty_profile, model_profile
from test_documents import sample_pdf
from workspace_fixture import EmptyWorkspace


class WorkspaceTests(EmptyWorkspace):
    def confirmed_profile(self):
        # The caller still uses the normal validation and confirmation path.
        profile = empty_profile()
        profile["identity"].update(legal_name="Alex Test", email="alex@example.test", country="US")
        profile.update(confirmed=True, skills=["Python"])
        return self.w.save_profile(profile)

    def test_duplicate_url_and_detached_records(self):
        # A repeated user link should reuse its row, and reads cannot mutate storage.
        first = self.w.add_job({"url": "https://jobs.example.test/role"})
        second = self.w.add_job({"url": "https://jobs.example.test/role"})
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.w.store.all("job")), 1)
        first["status"] = "submitted"
        self.assertEqual(self.w.store.get("job", first["id"])["status"], "new")

    def test_only_confirmed_facts_are_canonical(self):
        # Client-supplied fact IDs cannot create evidence or bypass user confirmation.
        draft = empty_profile()
        draft["facts"] = [{"id": "invented", "text": "Ten professional years", "confirmed": True}]
        self.assertEqual(self.w.save_profile(draft)["facts"], [])
        confirmed = self.confirmed_profile()
        self.assertIn("skills.0", {fact["id"] for fact in confirmed["facts"]})
        self.assertNotIn("invented", {fact["id"] for fact in confirmed["facts"]})
        confirmed["preferences"].update(disability="yes", veteran="decline")
        confirmed = self.w.save_profile(confirmed)
        screened = model_profile(confirmed)
        self.assertNotIn("disability", screened["preferences"])
        self.assertFalse(any(fact["kind"] == "disclosure" for fact in screened["facts"]))

    def test_profile_changes_flag_only_filled_forms(self):
        # A form filled with earlier answers needs a check; every other row reads the new profile when it starts.
        profile = self.confirmed_profile()
        jobs = {}
        for status in ("new", "needs_review", "skipped", "manual_review", "preparing", "submitted", "submission_unknown"):
            job = self.w.store.add_job(f"https://jobs.example.test/{status}")
            self.w.store.job(job["id"], status=status)
            jobs[status] = job["id"]
        sent = self.w.store.add_job("https://jobs.example.test/sent")["id"]
        self.w.store.job(sent, status="manual_review", manual_status="submitted")  # The user sent this form and said so.
        profile["identity"]["phone"] = "+1 415 555 0101"
        saved = self.w.save_profile(profile)
        self.assertEqual(saved["revision"], profile["revision"] + 1)
        for status, job_id in jobs.items():
            expected = "needs_review" if status == "manual_review" else status
            with self.subTest(status=status):
                self.assertEqual(self.w.store.get("job", job_id)["status"], expected)
        self.assertEqual((self.w.store.get("job", sent)["status"], self.w.store.get("job", sent)["exceptions"]), ("manual_review", []))

    def test_transcript_change_flags_filled_forms_and_revision(self):
        # A form filled with the earlier transcript needs a check, without repeating renderer tests.
        profile = self.confirmed_profile()
        profile = self.w.save_profile({**profile, "education": [{"school_id": "school", "institution": "Example College"}]})
        job = self.w.store.add_job("https://jobs.example.test/role")
        self.w.store.job(job["id"], status="manual_review")
        upload = {"filename": "transcript.pdf", "kind": "transcript", "school_id": "school",
                  "data": base64.b64encode(b"synthetic").decode()}
        with patch.object(self.w.docs, "import_file", return_value={"id": "transcript-v2"}):
            self.w.import_file(upload)
        saved = self.w.profile()
        self.assertEqual(saved["education"][0]["transcript_id"], "transcript-v2")
        self.assertEqual(saved["revision"], profile["revision"] + 1)
        self.assertEqual(self.w.store.get("job", job["id"])["status"], "needs_review")
        self.assertIn("transcript changed", self.w.store.get("job", job["id"])["exceptions"][0])

    def test_import_accepts_resumes_and_transcripts_and_refuses_every_other_kind(self):
        # The importer is replaced, so nothing is rendered; real resume imports are covered with the resume tests.
        upload = {"filename": "file.pdf", "data": base64.b64encode(b"synthetic").decode()}
        with patch.object(self.w.docs, "import_file", return_value={"id": "new"}) as importer:
            for kind in ("profile", "cover_letter", "", None, ["resume"]):
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "Unknown document import kind"):
                    self.w.import_file({**upload, "kind": kind})
            with self.assertRaisesRegex(ValueError, "Invalid file upload"):
                self.w.import_file({**upload, "kind": "resume", "data": "not base64"})
            importer.assert_not_called()
            self.assertEqual(self.w.import_file({**upload, "kind": "resume"}), {"id": "new"})
        importer.assert_called_once_with("file.pdf", b"synthetic", "resume")
        self.assertEqual(self.w.store.get("resume_library", "main"), [{"document_id": "new", "role": "", "years": "", "levels": []}])

    def test_a_task_shown_as_finished_comes_with_what_it_added(self):
        # Reading the open run waits for a running import, so a state begun earlier must still show that task running.
        self.w.tasks["import"] = {"id": "import", "status": "running", "message": "Working…"}

        def finish_meanwhile():
            self.w.tasks["import"].update(status="done", message="Finished")
        with patch.object(self.w.agent.runs, "open_run", side_effect=finish_meanwhile):
            self.assertEqual(self.w.state()["tasks"][0]["status"], "running")
        self.assertEqual(self.w.state()["tasks"][0]["status"], "done")


class HttpBoundaryTests(AgentServerFixture):
    """The app's own window reaches a real loopback server; nothing else is contacted."""

    def test_resume_details_need_the_window_session_and_the_native_picker_route_is_gone(self):
        data = {"document_id": "missing", "role": "", "years": "", "levels": []}
        self.assertEqual(self.window("POST", "/api/resume/details", data, Cookie="")[0], 403)
        self.assertEqual(self.window("POST", "/api/resume/details", data)[0], 400)
        for body in ({}, {"path": "/example/file.pdf"}):
            self.assertEqual(self.window("POST", "/api/choose-resume", body), (400, {"error": "Unknown action."}))

    def finished(self):
        """Poll the state as the window does until the background task ends."""
        for _ in range(600):
            state = self.window("GET", "/api/state")[1]
            if all(task["status"] != "running" for task in state["tasks"]):
                return state
            time.sleep(.05)
        self.fail("The background task did not finish.")

    def test_a_resume_uploaded_through_the_window_joins_the_library(self):
        """The window posts a file's name and bytes; the import runs as the background task named import."""
        content = sample_pdf()
        upload = {"filename": "Résumé — Alex.pdf", "kind": "resume", "data": base64.b64encode(content).decode()}
        self.assertEqual(self.window("POST", "/api/import", upload, Cookie="")[0], 403)
        self.assertEqual(self.window("POST", "/api/import", upload), (200, {"task": "import"}))
        state = self.finished()
        (task,), (resume,) = state["tasks"], state["resumes"]
        self.assertEqual((task["id"], task["status"], task["result"]["id"]), ("import", "done", resume["id"]))
        self.assertEqual((resume["filename"], resume["kind"], resume["category"]), (upload["filename"], "resume", "General"))
        self.assertEqual(self.window("GET", "/asset/" + resume["source_path"]), (200, content))
        # The window asks for its state every few seconds, so neither a resume's row nor the finished task carries the file's text.
        for private in (str(self.root), str(self.root.resolve()), "Alex Sample"):
            self.assertNotIn(private, json.dumps(state))
        self.assertEqual(self.window("POST", "/api/import", {**upload, "kind": "profile"}), (200, {"task": "import"}))
        (task,) = self.finished()["tasks"]
        self.assertEqual((task["status"], task["message"]), ("error", "Unknown document import kind."))

    def test_removal_route_validates_session_and_selection(self):
        # The same local authorization boundary protects bulk removal.
        job = self.workspace.store.add_job("https://example.test/jobs/1")
        data = {"ids": [job["id"]]}
        self.assertEqual(self.window("POST", "/api/jobs/remove", data, Cookie="")[0], 403)
        self.assertEqual(self.window("POST", "/api/jobs/remove", {"ids": []})[0], 400)
        self.assertEqual(self.window("POST", "/api/jobs/remove", data), (200, {"removed": 1}))
        self.assertEqual(self.workspace.state()["jobs"], [])

    def test_status_route_takes_only_not_started_needs_input_and_submitted(self):
        # Draft and Skipped are no longer choices: an application the user gives up on is removed instead.
        job = self.workspace.store.add_job("https://example.test/jobs/1")
        change = {"id": job["id"], "previous": "new"}
        for status in ("draft", "skipped"):
            self.assertEqual(self.window("POST", "/api/job/status", {**change, "status": status}),
                             (400, {"error": "Choose an available application status."}))
        self.assertEqual(self.window("POST", "/api/job/status", {**change, "status": "submitted"}, Cookie="")[0], 403)
        self.assertNotIn("manual_status", self.workspace.state()["jobs"][0])
        previous = "new"
        for status in ("needs_review", "submitted", "new"):
            reply = self.window("POST", "/api/job/status", {"id": job["id"], "previous": previous, "status": status})
            self.assertEqual(reply, (200, {"id": job["id"], "manual_status": status}))
            previous = status
        self.assertEqual(self.workspace.state()["jobs"][0]["manual_status"], "new")

    def test_malformed_profile_and_json_leave_state_intact(self):
        # Invalid object shapes are user errors, not partial profile replacements.
        original = self.workspace.profile()
        for body in ("{", "[]", "null", '{"identity":null}', '{"skills":[{}]}'):
            with self.subTest(body=body):
                self.assertEqual(self.window("POST", "/api/profile", body)[0], 400)
                self.assertEqual(self.workspace.profile(), original)
        self.assertEqual(self.window("POST", "/api/unknown", {})[0], 400)

    def test_account_password_is_shared_by_employer_and_bound_to_signin_origin(self):
        # Different roles reuse one saved employer account without exposing its password.
        job = self.workspace.store.add_job("https://jobs.example.test/role")
        self.workspace.store.job(job["id"], company="Example Company")
        data = {"id": job["id"], "account": "alex@example.test", "account_origin": "https://careers.example.test", "password": "synthetic-password"}
        self.assertEqual(self.window("POST", "/api/job/account", data)[0], 200)
        account = self.workspace.store.all("employer_account")[0]
        self.assertEqual(self.workspace.secrets.get(account["secret_key"]), "synthetic-password")
        second = self.workspace.store.add_job("https://jobs.example.test/another-role")
        self.workspace.store.job(second["id"], company="EXAMPLE COMPANY")
        shown = next(row for row in self.workspace.state()["jobs"] if row["id"] == second["id"])
        self.assertEqual((shown["account"], shown["employer_account_id"]), (data["account"], account["id"]))
        conflict = {**data, "id": second["id"], "account": "different@example.test"}
        self.assertEqual(self.window("POST", "/api/job/account", conflict)[0], 400)
        self.assertEqual(len(self.workspace.store.all("employer_account")), 1)
        changed = {**data, "account_origin": "https://different.example.test", "password": ""}
        self.assertEqual(self.window("POST", "/api/job/account", changed)[0], 400)
        self.assertEqual(self.workspace.store.get("job", job["id"])["account_origin"], data["account_origin"])
        self.assertEqual(self.window("POST", "/api/job/account", {**data, "id": "unknown"})[0], 400)
        self.assertEqual(self.window("POST", "/api/job/account", {**data, "account_origin": "https://careers.example.test/login"})[0], 400)
        self.assertNotIn("synthetic-password", str(self.window("GET", "/api/state")[1]))

    def test_background_work_blocks_profile_edits_and_allows_quit(self):
        """An active task protects workspace data while the user can still quit."""
        self.workspace.tasks['synthetic'] = {'status': 'running'}
        original = self.workspace.profile()
        reply = self.window('POST', '/api/profile', {**original, 'skills': ['Python']})
        self.assertEqual(reply, (400, {'error': 'A task is running. Wait before changing the workspace.'}))
        self.assertEqual(self.workspace.profile(), original)
        # Reading a saved password changes nothing, and the Accounts page asks for each only once.
        self.workspace.store.put('employer_account', 'one', {'id': 'one', 'secret_key': 'synthetic'})
        self.workspace.secrets.set('synthetic', 'synthetic-password')
        self.assertEqual(self.window('POST', '/api/account/password', {'id': 'one'}), (200, {'password': 'synthetic-password'}))
        runs = self.workspace.agent.runs
        with patch.object(runs, 'quit', wraps=runs.quit) as quit:  # Quit ends the open run as stopped by the user.
            self.assertEqual(self.window('POST', '/api/shutdown', {}), (200, {'closed': True}))
        self.assertTrue(self.workspace.agent.stop.is_set())
        quit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
