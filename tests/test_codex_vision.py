"""Exercise the configured Codex hook as a subprocess. No Chrome session or personal data is used."""

import json
import re
import subprocess
import tomllib
import unittest
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "agent"
CONTROL = "mcp__cua_repl__js"
SCREEN = "await chrome.getScreenshot()"


class CodexVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Read the command Codex actually loads for this project."""
        config = tomllib.loads((AGENT / ".codex/config.toml").read_text())
        cls.guard, = config["hooks"]["PreToolUse"]
        cls.command = cls.guard["hooks"][0]["command"]
        assert config["features"]["hooks"]

    def check(self, code, name=CONTROL, allowed=False):
        """A refusal must be explicit and must never echo the field's contents."""
        self.assertRegex(name, self.guard["matcher"])
        event = {"tool_name": name, "tool_input": {"code": code}}
        result = subprocess.run(["/bin/sh", "-c", self.command], cwd=AGENT, input=json.dumps(event),
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0 if allowed else 2, code)
        self.assertEqual(result.stdout, "")
        self.assertEqual(bool(result.stderr), not allowed)
        self.assertNotIn("private-value", result.stderr)

    def test_documented_actions_and_applydesk_remain_available(self):
        """Each line of the instructions must work as its own Computer Use call."""
        instructions = (AGENT / "AGENTS.md").read_text()
        examples, = re.findall(r"\x60{3}js\n(.*?)\x60{3}", instructions, re.S)
        self.assertIn("blank tab", instructions)
        for line in examples.strip().splitlines():
            self.check(line, allowed=True)
        self.check('await chrome.paste("First\\nSecond"); ' + SCREEN, allowed=True)
        self.check('await chrome.pressKey("super+shift+g"); ' + SCREEN, allowed=True)
        self.check(None, "mcp__applydesk__begin_job", allowed=True)
        self.check(None, "mcp__cua_repl__turn_ended", allowed=True)

    def test_other_mcp_routes_cannot_inspect_the_form(self):
        """Block alternate browser tools and unscoped execution inside the agent project."""
        for name in ("mcp__node_repl__js", "mcp__playwright__browser_snapshot", "mcp__chrome__get_page_text",
                     "mcp__computer-use__get_ax_state", "mcp__cua_repl__js_reset"):
            self.check(SCREEN, name)

    def test_only_literal_visual_actions_are_allowed(self):
        """No tree queries, element references, background scripts, action batches or blind keyboard navigation."""
        calls = ["getAXState()", "getAXStateAndScreenshot()", "click(42)", "click([true,2])",
                 "scroll(1,\"down\",2)", 'setValue(3,"private-value")', "click([x,y])", 'pressKey("Tab")',
                 'pressKey("super+alt+i")', 'typeText("private-value\\n")', 'paste("view-source:https://example.test")',
                 'typeText("javascript:void(0)")', "paste(answer)", "click([10,20]); await chrome.click([30,40])"]
        for call in calls:
            self.check(f"await chrome.{call}; {SCREEN}")
        for code in (None, "", "await chrome.click([10,20])", "await cua.getBrowser({id:'chrome'})",
                     "await tab.playwright.evaluate('private-value')", "await cua.getState()", SCREEN + "; extra()"):
            self.check(code)
