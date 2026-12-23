"""The agent folder limits page lookups to the resume field and uploads to resumes saved in ApplyDesk."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

AGENT = Path(__file__).resolve().parent.parent / "agent/.claude"
CHROME = "mcp__claude-in-chrome__"
QUERY = "resume file upload input"


class BrowserGuardTests(unittest.TestCase):
    def setUp(self):
        """A synthetic data folder with one resume chosen in Profile."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data, self.resume = temp.name, "/Users/example/Resume:1.pdf"
        entry = Path(temp.name) / "documents/one"
        entry.mkdir(parents=True)
        (entry / ".location").write_text(json.dumps({"path": self.resume}))

    def run_hook(self, raw):
        """Run the hook as Claude Code does and return its exit code."""
        return subprocess.run([sys.executable, str(AGENT / "hooks/browser_guard.py")], input=raw, capture_output=True,
                              text=True, timeout=10, env={**os.environ, "APPLYDESK_DATA_DIR": self.data}).returncode

    def check(self, name, data):
        return self.run_hook(json.dumps({"tool_name": CHROME + name, "tool_input": data}))

    def test_only_the_exact_resume_query_is_allowed(self):
        self.assertEqual(self.check("find", {"query": QUERY, "tabId": 1}), 0)
        for query in ("email field", QUERY + " and all other fields", "", None):
            self.assertEqual(self.check("find", {"query": query, "tabId": 1}), 2)

    def test_only_a_saved_resume_can_be_uploaded(self):
        self.assertEqual(self.check("file_upload", {"paths": [self.resume], "ref": "ref_1"}), 0)
        secret = self.data + "/passwords.json"
        for data in ({"paths": [secret]}, {"paths": [self.resume, secret]}, {"paths": []}, {}, {"paths": self.resume},
                     {"paths": ["/Users/example/../example/Resume:1.pdf"]},
                     {"paths": [self.resume], "files": [{"name": "x", "data": "eA=="}]}):
            self.assertEqual(self.check("file_upload", data), 2, data)

    def test_batches_cannot_carry_a_limited_tool(self):
        click = {"name": "computer", "input": {"action": "screenshot"}}
        self.assertEqual(self.check("browser_batch", {"actions": [click]}), 0)
        for name in ("find", CHROME + "find", "file_upload"):
            limited = {"name": name, "input": {"query": QUERY, "paths": [self.resume]}}
            self.assertEqual(self.check("browser_batch", {"actions": [click, limited]}), 2)
            self.assertEqual(self.check("browser_batch", {"actions": json.dumps([limited])}), 2)

    def test_unreadable_calls_are_refused(self):
        for raw in ("", "[]", "{}", json.dumps({"tool_name": CHROME + "browser_batch", "tool_input": {}})):
            self.assertEqual(self.run_hook(raw), 2)

    def test_settings_run_the_hook_and_keep_private_files_and_page_tools_off(self):
        settings = json.loads((AGENT / "settings.json").read_text())
        entry = settings["hooks"]["PreToolUse"][0]
        self.assertEqual(set(entry["matcher"].split("|")), {CHROME + name for name in ("find", "file_upload", "browser_batch")})
        self.assertIn("browser_guard.py", entry["hooks"][0]["command"])
        deny = settings["permissions"]["deny"]
        for tool in ("read_page", "get_page_text", "form_input", "javascript_tool"):
            self.assertIn(CHROME + tool, deny)
        for folder in ("~/Library/Application Support/ApplyDesk*/**", "~/Library/Keychains/**", "~/.ssh/**"):
            self.assertIn(f"Read({folder})", deny)
