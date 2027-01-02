"""The agent folder limits page lookups to three upload fields and uploads to the files staged for the job in progress."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.staged_upload import staged as staged_upload
from applydesk.upload_staging import staging_root
from guard_call import run_guard
from hub_fixture import HubFixture

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "agent/.claude"
CHROME = "mcp__claude-in-chrome__"
QUERIES = ("resume file upload input", "transcript file upload input", "cover letter file upload input")
STAGING_RULE = "Read(~/Library/Caches/ApplyDesk/uploads/**)"


def run_hook(data_dir, raw, **more):
    """One call of the hook, always against a synthetic data folder."""
    return run_guard(AGENT / "hooks/browser_guard.py", raw, data_dir, **more)


class BrowserGuardTests(HubFixture):
    def check(self, name, data, cwd=None):
        """The hook's exit code for one browser call: 0 lets it through, 2 blocks it."""
        return run_hook(self.w.root, json.dumps({"tool_name": CHROME + name, "tool_input": data}), cwd=cwd).returncode

    def upload(self, *paths, cwd=None, **more):
        """The exit code for an upload of these paths to one file field."""
        return self.check("file_upload", {"paths": list(paths), "ref": "ref_1", "tabId": 1, **more}, cwd)

    def codex_upload(self, job, paths, screenshot_job):
        """Exercise the installed-style hook with a chooser and the tab checked after attaching."""
        code = f"await pick_j{job}.setFiles({json.dumps(paths)}); await j{screenshot_job}.getScreenshot()"
        event = {"tool_name": "mcp__cua_repl__js", "tool_input": {"code": code}}
        return run_guard(AGENT.parent / ".codex/vision_guard.py", json.dumps(event), self.w.root).returncode

    def link_transcript(self):
        """Two schools share a name; only the first has a transcript."""
        self.document("transcript", "transcript")
        profile = self.w.profile()
        profile["education"] = [{"school_id": "first", "institution": "College", "transcript_id": "transcript"},
                                {"school_id": "second", "institution": "College"}]
        self.w.save_profile(profile)

    def test_only_the_three_exact_queries_can_look_up_a_field(self):
        for query in QUERIES:
            self.assertEqual(self.check("find", {"query": query, "tabId": 1}), 0, query)
        for query in ("email field", "file upload input", "portfolio file upload input", "Resume file upload input",
                      QUERIES[0] + " ", QUERIES[0] + " and all other fields", "cover letter", "", None, [QUERIES[0]]):
            self.assertEqual(self.check("find", {"query": query, "tabId": 1}), 2, query)
        self.assertEqual(self.check("find", {"tabId": 1}), 2)

    def test_job_scoped_uploads_cannot_use_another_active_jobs_identical_resume(self):
        """Codex must supply the job that owns this copy even when both applications use the same resume."""
        first = self.jobs[0]
        second = self.save(2, company="Another Co", url="https://other.example.test/jobs/2")["job_id"]
        run = self.start()
        left, right = (self.begin(run, job)["resume"]["path"] for job in (first, second))
        self.assertNotEqual(left, right)
        self.assertEqual(Path(left).read_bytes(), Path(right).read_bytes())
        self.assertEqual(self.codex_upload(first, [left], first), 0)
        self.assertEqual(self.codex_upload(first, [right], first), 2)
        self.assertEqual(self.codex_upload(first, [left], second), 2)
        self.assertEqual(self.codex_upload(first, [left, right], first), 2)
        with patch.dict(os.environ, {"APPLYDESK_DATA_DIR": str(self.w.root)}):
            self.assertTrue(staged_upload(left, first))
            self.assertTrue(staged_upload(right, second))
            self.assertFalse(staged_upload(right, first))
            for other in (second, None, "", False, [], "unknown"):
                self.assertFalse(staged_upload(left, other), other)
            self.finish(run, first, "needs_input", "Which office do you prefer?")
            self.assertEqual(self.codex_upload(first, [left], first), 2)
            self.assertFalse(staged_upload(left, first))
            self.assertTrue(staged_upload(right, second))
            self.assertEqual(self.codex_upload(second, [right], second), 0)
            Path(right).chmod(0o600)
            Path(right).write_bytes(b"altered resume")
            self.assertFalse(staged_upload(right, second))
            self.assertEqual(self.codex_upload(second, [right], second), 2)

    def test_the_native_picker_takes_a_staged_path_until_the_job_ends(self):
        """Go to Folder is the one way to name a file there, so the path is checked as it is entered."""
        def enter(path):
            code = f"await chrome.typeText({json.dumps(path)}); await chrome.getScreenshot()"
            event = {"tool_name": "mcp__cua_repl__js", "tool_input": {"code": code}}
            return run_guard(AGENT.parent / ".codex/vision_guard.py", json.dumps(event), self.w.root).returncode
        run = self.start()
        path = self.begin(run, self.jobs[0])["resume"]["path"]
        original = str(self.w.docs.asset(self.w.docs.get("resume")["source_path"]))
        self.assertEqual([enter(text) for text in (path, original, str(Path(path).parent), path + "/..")], [0, 2, 2, 2])
        Path(path).chmod(0o600)
        Path(path).write_bytes(b"altered resume")
        self.assertEqual(enter(path), 2)
        self.finish(run, self.jobs[0], "needs_input", "Which office do you prefer?")
        path = self.begin(run, self.jobs[0])["resume"]["path"]
        self.assertEqual(enter(path), 0)
        self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual(enter(path), 2)

    def test_files_staged_for_the_job_in_progress_can_be_uploaded_until_it_ends(self):
        """A shared school name grants nothing: the one transcript is staged for the school it is linked to."""
        self.link_transcript()
        run = self.start()
        brief = self.begin(run, self.jobs[0])
        transcript, = brief["transcripts"]
        self.assertEqual(transcript["school_id"], "first")
        staged = [brief["resume"]["path"], transcript["path"]]
        self.assertEqual([Path(path).name for path in staged], ["resume.pdf", "Transcript.pdf"])
        self.assertEqual([self.upload(path) for path in staged], [0, 0])
        self.finish(run, self.jobs[0], "needs_input", "Which office do you prefer?")
        self.assertEqual([self.upload(path) for path in staged], [2, 2])
        # The same bytes put back at a staged path stay refused: the open run no longer lists them.
        copy = Path(staged[0])
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(self.w.docs.original_bytes("resume"))
        self.assertEqual(self.upload(staged[0]), 2)
        again = self.begin(run, self.jobs[0])
        staged = [again["resume"]["path"], again["transcripts"][0]["path"]]
        self.assertEqual([self.upload(path) for path in staged], [0, 0])
        self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual([self.upload(path) for path in staged], [2, 2])

    def test_a_cover_letter_can_be_uploaded_only_while_the_open_run_lists_it_for_a_job_in_progress(self):
        """The hook asks the run record alone, so a file that write_cover_letter stages needs no rule of its own."""
        data = b"synthetic cover letter PDF"
        path = self.w.staging.for_job(self.jobs[0]).stage("letter", "Alex Test Cover Letter.pdf", data)
        hashes = {path: hashlib.sha256(data).hexdigest()}

        def saved(entry, **changes):
            """An open run with one job in progress, whose entry lists the files that job may attach."""
            return {"id": "synthetic-run", "status": "running", "in_progress": {self.jobs[0]: entry}, **changes}
        run = saved({"upload_hashes": hashes})
        self.w.store.put("application_run", run["id"], run)
        self.assertEqual((self.check("find", {"query": QUERIES[2], "tabId": 1}), self.upload(path)), (0, 0))
        # Another job in progress beside it changes nothing: each path is listed by its own job.
        self.w.store.put("application_run", run["id"], {**run, "in_progress": {"other": {"upload_hashes": {}}, **run["in_progress"]}})
        self.assertEqual(self.upload(path), 0)
        unlisted = {key: value for key, value in run.items() if key != "in_progress"}
        for record in ({**run, "in_progress": {}}, {**run, "status": "ended"}, {**run, "status": "interrupted"},
                       saved({"upload_hashes": {}}), saved({"upload_hashes": None}), saved({}), unlisted,
                       # As an earlier version listed them, for the run as a whole: no job in progress names the file.
                       {**unlisted, "current_job": self.jobs[0], "upload_hashes": hashes},
                       saved({"upload_hashes": {path: hashlib.sha256(b"another letter").hexdigest()}})):
            self.w.store.put("application_run", run["id"], record)
            self.assertEqual(self.upload(path), 2, record)
        # Even a listed path is refused unless it is the full resolved one, as when a link has taken the staging folder's place.
        copy, link = Path(path), self.w.root.resolve() / "link"
        link.symlink_to(copy.parent, target_is_directory=True)
        indirect = (str(link / copy.name), f"{copy.parent}/../{copy.parent.name}/{copy.name}", copy.name)
        listed = saved({"upload_hashes": {name: hashes[path] for name in (path, *indirect)}})
        self.w.store.put("application_run", run["id"], listed)
        self.assertEqual([self.upload(name, cwd=copy.parent) for name in (path, *indirect)], [0, 2, 2, 2])

    def test_nothing_but_one_listed_path_with_its_staged_bytes_is_accepted(self):
        self.link_transcript()
        brief = self.begin(self.start(), self.jobs[0])
        resume, transcript = brief["resume"]["path"], brief["transcripts"][0]["path"]
        copy, root = Path(resume), self.w.root.resolve()
        # The stored original, a secret beside the database and a stray file among the staged ones all hold the resume's bytes.
        original = self.w.docs.asset(self.w.docs.get("resume")["source_path"])
        secret, stray, link, folder = root / "passwords.json", copy.parent / "Other.pdf", root / "link.pdf", root / "linked"
        for file in (secret, stray):
            file.write_bytes(copy.read_bytes())
        link.symlink_to(copy)
        folder.symlink_to(copy.parent, target_is_directory=True)
        self.assertEqual((original.read_bytes(), original.is_relative_to(self.w.docs.root)), (copy.read_bytes(), True))
        indirect = (link, folder / copy.name, f"{copy.parent}/../{copy.parent.name}/{copy.name}", f"{copy.parent}/./{copy.name}",
                    f"{copy.parent}//{copy.name}", resume + "/", "/" + resume, resume.upper())
        for path in (original, secret, stray, *indirect):
            self.assertEqual(self.upload(str(path)), 2, path)
        self.assertEqual(self.upload(copy.name, cwd=copy.parent), 2)
        for data in ({"paths": [resume, transcript]}, {"paths": [resume, resume]}, {"paths": []}, {}, {"paths": resume},
                     {"paths": [[resume]]}, {"paths": [None]}, {"paths": [resume], "files": [{"name": "x", "data": "eA=="}]}):
            self.assertEqual(self.check("file_upload", data), 2, data)
        call = json.dumps({"tool_name": CHROME + "file_upload", "tool_input": {"paths": [resume]}})
        with tempfile.TemporaryDirectory() as empty:  # Without the workspace's database there is no run to ask.
            self.assertEqual(run_hook(empty, call).returncode, 2)
        # Each call above was refused for its own reason: the staged copies were uploadable all along.
        self.assertEqual((self.upload(resume, files=[]), self.upload(transcript)), (0, 0))
        Path(transcript).chmod(0o600)
        Path(transcript).write_bytes(b"changed")
        self.assertEqual((self.upload(resume), self.upload(transcript)), (0, 2))
        Path(transcript).unlink()
        self.assertEqual((self.upload(resume), self.upload(transcript)), (0, 2))

    def test_batches_cannot_carry_a_limited_tool(self):
        """Not even a lookup or an upload that passes on its own."""
        resume = self.begin(self.start(), self.jobs[0])["resume"]["path"]
        click = {"name": "computer", "input": {"action": "screenshot"}}
        self.assertEqual(self.check("browser_batch", {"actions": [click]}), 0)
        self.assertEqual((self.check("find", {"query": QUERIES[0], "tabId": 1}), self.upload(resume)), (0, 0))
        for name in ("find", CHROME + "find", "file_upload", CHROME + "file_upload"):
            limited = {"name": name, "input": {"query": QUERIES[0], "paths": [resume]}}
            self.assertEqual(self.check("browser_batch", {"actions": [click, limited]}), 2, name)
            self.assertEqual(self.check("browser_batch", {"actions": json.dumps([limited])}), 2, name)

    def test_batches_cannot_carry_a_tool_that_the_settings_turn_off(self):
        """The settings' deny list names each tool on its own; inside a batch only this hook sees them."""
        deny = json.loads((AGENT / "settings.json").read_text())["permissions"]["deny"]
        page_tools = [name.removeprefix(CHROME) for name in deny if name.startswith(CHROME)]
        self.assertEqual(len(page_tools), 7)
        click = {"name": "computer", "input": {"action": "screenshot"}}
        for tool in page_tools:
            for name in (tool, CHROME + tool, tool.upper(), f" {tool} "):
                self.assertEqual(self.check("browser_batch", {"actions": [click, {"name": name, "input": {}}]}), 2, name)
        for name in ("File_Upload", " find", "FIND", CHROME + "FILE_UPLOAD", "browser_batch", CHROME + "browser_batch", 5, None):
            self.assertEqual(self.check("browser_batch", {"actions": [{"name": name, "input": {}}]}), 2, name)
        for name in ("computer", "navigate", "tabs_create_mcp", "tabs_close_mcp", "tabs_context_mcp", "resize_window"):
            self.assertEqual(self.check("browser_batch", {"actions": [click, {"name": name, "input": {}}]}), 0, name)

    def test_unreadable_calls_and_other_tools_are_refused_with_the_same_one_line(self):
        """Whatever goes wrong inside the hook, Claude is shown the fixed refusal and never a trace of the failure."""
        calls = ("", "[]", "{}", "[" * 100000, json.dumps({"tool_name": CHROME + "browser_batch", "tool_input": {}}),
                 json.dumps({"tool_name": CHROME + "find", "tool_input": []}),
                 json.dumps({"tool_name": CHROME + "file_upload", "tool_input": {"paths": ["/synthetic\u0000/Resume.pdf"]}}),
                 json.dumps({"tool_name": CHROME + "navigate", "tool_input": {"url": "https://example.test"}}))
        results = [run_hook(self.w.root, raw) for raw in calls]
        self.assertEqual([(result.returncode, result.stdout) for result in results], [(2, "")] * len(calls))
        refusal, = {result.stderr for result in results}
        self.assertEqual(refusal.count("\n"), 1)
        for words in (*QUERIES, "not in a batch", "begin_job", "write_cover_letter", "job in progress", "this folder turns off"):
            self.assertIn(words, refusal)
        find = json.dumps({"tool_name": CHROME + "find", "tool_input": {"query": QUERIES[0]}})
        # Started as Claude Code starts it, the script says the same.
        for allowed in (run_hook(self.w.root, find), run_hook(self.w.root, find, launch=True)):
            self.assertEqual((allowed.returncode, allowed.stdout, allowed.stderr), (0, "", ""))
        for raw in calls[:2]:
            refused = run_hook(self.w.root, raw, launch=True)
            self.assertEqual((refused.returncode, refused.stdout, refused.stderr), (2, "", refusal))


class AgentSettingsTests(unittest.TestCase):
    def setUp(self):
        """The project settings Claude Code loads when it starts in the agent folder."""
        self.settings = json.loads((AGENT / "settings.json").read_text())

    def test_settings_run_the_hook_and_keep_private_files_and_page_tools_off(self):
        entry = self.settings["hooks"]["PreToolUse"][0]
        self.assertEqual(set(entry["matcher"].split("|")), {CHROME + name for name in ("find", "file_upload", "browser_batch")})
        command = entry["hooks"][0]["command"]
        self.assertIn("browser_guard.py", command)
        # Claude Code blocks a call only on exit code 2, so a hook that cannot even start must end with it too.
        self.assertTrue(command.startswith("python3 -I ") and command.endswith(" || exit 2"), command)
        deny = self.settings["permissions"]["deny"]
        for tool in ("read_page", "get_page_text", "form_input", "javascript_tool", "upload_image"):
            self.assertIn(CHROME + tool, deny)
        # The Claude desktop app offers a terminal and a browser of its own, which Bash and the Chrome names do not cover.
        for server in ("mcp__terminal", "mcp__Claude_Browser", "mcp__computer-use"):
            self.assertIn(server, deny)
        for folder in ("~/Library/Application Support/ApplyDesk*/**", "~/Library/Keychains/**", "~/.ssh/**"):
            self.assertIn(f"Read({folder})", deny)

    def test_claude_may_read_the_staging_folder_and_nothing_else_outside_the_agent_folder(self):
        """Chrome uploads only what the session may read: the staged copies lie in the one folder allowed, outside the denied ones."""
        self.assertEqual(self.settings["permissions"]["allow"], ["mcp__applydesk", STAGING_RULE])
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            support = home / "Library/Application Support"
            support.mkdir(parents=True)
            with patch.object(Path, "home", return_value=home):
                roots = [staging_root(support / name) for name in ("ApplyDesk", "ApplyDesk-test")]
        readable = home / STAGING_RULE.removeprefix("Read(~/").removesuffix("/**)")
        for root in roots:
            self.assertEqual((root.parent, root.is_relative_to(support)), (readable, False))

    def test_the_rules_and_the_guide_give_the_queries_the_hook_accepts(self):
        """A query worded differently in the rules would be refused, and no field could be found."""
        for name in ("agent/.claude/skills/applydesk/SKILL.md", "agent/README.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for query in QUERIES:
                self.assertIn(f"`{query}`", text, name)
