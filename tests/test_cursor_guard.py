"""Exercise the configured Cursor hook. No Chrome session or personal data is used."""

import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from applydesk.tool_catalog import AGENT_DEFINITIONS

AGENT = Path(__file__).resolve().parents[1] / "agent"
CHROME = {"scope": "app", "pid": 42, "target_id": "chrome"}
POINT = {"target": CHROME, "x": 10, "y": 20, "coordinate_token": "t"}


class CursorGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Load the hooks Cursor reads for this project, and the script they run."""
        cls.block, cls.guard = json.loads((AGENT / ".cursor/hooks.json").read_text())["hooks"]["preToolUse"]
        spec = importlib.util.spec_from_file_location("cursor_vision_guard", AGENT / ".cursor/hooks/vision_guard.py")
        cls.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.script)

    def check(self, name, data=None, server="Computer Use", allowed=False):
        """Judge one call, with process 42 standing in for Google Chrome."""
        event = {"tool_name": f"MCP:{name}", "tool_input": data or {}, "mcp_server_name": server}
        with patch.object(self.script, "is_chrome", lambda pid: pid == 42):
            self.assertEqual(bool(self.script.allowed(event)), allowed, (server, name, data))

    def run_hook(self, raw):
        """Start the configured command as Cursor does and read its decision."""
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(["/bin/sh", "-c", self.guard["command"]], cwd=AGENT, input=raw, text=True,
                                  capture_output=True, timeout=10, env={**os.environ, "APPLYDESK_DATA_DIR": folder})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("private-value", done.stdout + done.stderr)
        return json.loads(done.stdout)["permission"]

    def test_hooks_cover_every_route_and_fail_closed(self):
        """Shell, edits and web tools stay blocked, and every MCP call reaches the guard."""
        for hook in (self.block, self.guard):
            self.assertTrue(hook["failClosed"])
        for name in ("Shell", "Write", "Delete", "WebFetch", "WebSearch"):
            self.assertRegex(name, self.block["matcher"])
        for name in ("MCP:begin_job", "MCP:browser_snapshot", "MCP:computer_click"):
            self.assertRegex(name, self.guard["matcher"])
            self.assertIsNone(re.search(self.block["matcher"], name))

    def test_the_configured_command_answers_for_itself(self):
        """An allowed call needs explicit output, and malformed input is refused."""
        call = {"tool_name": "MCP:application_rules", "tool_input": {"topic": "workflow"}}
        self.assertEqual(self.run_hook(json.dumps({**call, "mcp_server_name": "project-0-agent-applydesk"})), "allow")
        self.assertEqual(self.run_hook(json.dumps(call)), "allow")
        self.assertEqual(self.run_hook(json.dumps({"tool_name": "MCP:browser_tabs", "tool_input": {"action": "list"}})), "deny")
        typed = {"target": {**CHROME, "pid": os.getpid()}, "text": "private-value"}
        self.assertEqual(self.run_hook(json.dumps({"tool_name": "MCP:computer_type", "tool_input": typed,
                                                   "mcp_server_name": "Computer Use"})), "deny")
        for raw in ("", "[]", "{private-value"):
            self.assertEqual(self.run_hook(raw), "deny")

    def test_only_applydesk_and_computer_use_are_reachable(self):
        """Other servers can read a page, and a similar name must not pass for ApplyDesk."""
        self.check("begin_job", {"run_id": "r"}, "applydesk", allowed=True)
        self.check("begin_job", {"run_id": "r"}, "project-3-agent-applydesk", allowed=True)
        for server in ("cursor-ide-browser", "cursor-app-control", "my-applydesk", "applydesk-helper", "", None):
            self.check("browser_snapshot", {}, server)
        for server in ("cursor-ide-browser", "my-applydesk", "applydesk-helper", ""):
            self.check("begin_job", {"run_id": "r"}, server)
            self.check("computer_screenshot", {"target": CHROME}, server)

    def test_a_call_without_its_server_is_judged_by_the_exact_tool(self):
        """Cursor 3.37's background service names no server. ApplyDesk's own tools and the visible Chrome actions still work."""
        self.assertEqual(self.script.APPLYDESK_TOOLS, set(AGENT_DEFINITIONS))
        for name in self.script.APPLYDESK_TOOLS:
            self.check(name, {}, None, allowed=True)
        for server in (None, "cursor-computer-use"):
            self.check("computer_click", POINT, server, allowed=True)
            self.check("computer_click", {**POINT, "target": {**CHROME, "pid": 7}}, server)
            self.check("computer_type", {"target": CHROME, "text": "/etc/hosts"}, server)
            self.check("computer_app_state", {"target": CHROME}, server)
        for name in ("browser_tabs", "browser_cdp", "move_agent_to_root", "mcp_auth", "Begin_job", "begin_job ", "xbegin_job", ""):
            self.check(name, {}, None)

    def test_visible_actions_on_chrome_are_allowed(self):
        """The calls listed in AGENTS.md work, with input as an object or as JSON text."""
        for name, data in (("computer_apps", {}), ("computer_wait", {"ms": 500}), ("computer_screenshot", {"target": CHROME}),
                           ("computer_resolve_app", {"bundle_id": "com.google.Chrome"}), ("computer_click", POINT),
                           ("computer_click", {**POINT, "count": 3}), ("computer_scroll", {**POINT, "direction": "down", "amount": 3}),
                           ("computer_type", {"target": CHROME, "text": "D’Angelo, A."}),
                           ("computer_type", {"target": CHROME, "text": "https://example.test/jobs"}),
                           ("computer_key", {"target": CHROME, "key": "cmd+A"})):
            self.check(name, data, allowed=True)
            self.check(name, json.dumps(data), allowed=True)

    def test_page_structure_other_apps_and_the_whole_display_are_refused(self):
        """No accessibility tree, element reference, other app, display control or hidden click."""
        for name in ("computer_app_state", "computer_app_action", "computer_set_value", "computer_drag", "computer_start_control",
                     "mcp_auth"):
            self.check(name, {"target": CHROME})
        for target in (None, {"scope": "screen"}, {**CHROME, "pid": 7}):
            self.check("computer_screenshot", {"target": target})
            self.check("computer_click", {**POINT, "target": target})
        self.check("computer_screenshot")
        self.check("computer_click", {**POINT, "button": "right"})
        self.check("computer_click", {**POINT, "modifiers": ["cmd"]})
        self.check("computer_type", {"target": CHROME, "text": "a", "element_id": 3, "snapshot_id": "s"})
        self.check("computer_resolve_app", {"app_name": "Terminal"})
        for key in ("Tab", "cmd+alt+i", "cmd+v", None):
            self.check("computer_key", {"target": CHROME, "key": key})

    def test_typed_text_cannot_submit_run_script_or_name_an_unstaged_file(self):
        """Only the exact path ApplyDesk staged for a job may be entered."""
        for text in ("a\n", "a\tb", "javascript:void(0)", " view-source:https://example.test", "file:///etc/hosts", "/etc/hosts",
                     "~/Documents/a.pdf", "../a.pdf", None):
            self.check("computer_type", {"target": CHROME, "text": text})
        with patch.object(self.script, "staged", lambda path: path == "/staged/resume.pdf"):
            self.check("computer_type", {"target": CHROME, "text": "/staged/resume.pdf"}, allowed=True)
            self.check("computer_type", {"target": CHROME, "text": "/staged/other.pdf"})

    def test_process_check_reads_the_real_program(self):
        """A process ID that is not Chrome's is refused whatever the call claims."""
        for pid in (os.getpid(), 0, -1, True, "42", None):
            self.assertFalse(self.script.is_chrome(pid))

    def test_applydesks_own_window_is_not_the_users_chrome(self):
        """ApplyDesk's window runs the same program with a private data folder, so the program alone is not enough."""
        chrome = self.script.CHROME
        for command, expected in ((chrome, True), (chrome + " --restore-last-session", True),
                                  (chrome + "-other", False), ("/tmp/x " + chrome, False), ("", False),
                                  (chrome + " --app=http://127.0.0.1:1/ --user-data-dir=/data/interface --no-first-run", False)):
            with patch.object(self.script.subprocess, "run", return_value=SimpleNamespace(stdout=command + "\n")):
                self.assertEqual(self.script.is_chrome(42), expected, command)


if __name__ == "__main__":
    unittest.main()
