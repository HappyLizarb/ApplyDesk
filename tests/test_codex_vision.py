"""Exercise the configured Codex hook as a subprocess. No Chrome session or personal data is used."""

import json
import os
import re
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from guard_call import run_guard

AGENT = Path(__file__).resolve().parents[1] / "agent"
CONTROL = "mcp__cua_repl__js"
SCREEN = "await chrome.getScreenshot()"
TAB = "j" + "a" * 32
OTHER = "j" + "b" * 32


class CodexVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Read the command Codex actually loads for this project."""
        config = tomllib.loads((AGENT / ".codex/config.toml").read_text())
        cls.guard, = config["hooks"]["PreToolUse"]
        cls.command = cls.guard["hooks"][0]["command"]
        assert config["features"]["hooks"]
        workspace = tempfile.TemporaryDirectory()
        cls.addClassCleanup(workspace.cleanup)
        cls.env = {**os.environ, "APPLYDESK_DATA_DIR": workspace.name}

    def check(self, code, name=CONTROL, allowed=False, launch=False):
        """A refusal must be explicit and must never echo the field's contents. With launch, the configured command is run."""
        self.assertRegex(name, self.guard["matcher"])
        event = json.dumps({"tool_name": name, "tool_input": {"code": code}})
        if launch:
            result = subprocess.run(["/bin/sh", "-c", self.command], cwd=AGENT, input=event, text=True, capture_output=True, timeout=5, env=self.env)
        else:
            result = run_guard(AGENT / ".codex/vision_guard.py", event, self.env["APPLYDESK_DATA_DIR"], cwd=AGENT)
        self.assertEqual(result.returncode, 0 if allowed else 2, code)
        self.assertEqual(result.stdout, "")
        self.assertEqual(bool(result.stderr), not allowed)
        self.assertNotIn("private-value", result.stderr)

    def test_documented_actions_and_applydesk_remain_available(self):
        """Each line of the instructions must work as its own Computer Use call."""
        instructions = (AGENT / "AGENTS.md").read_text()
        examples = re.findall(r"\x60{3}js\n(.*?)\x60{3}", instructions, re.S)
        self.assertEqual(len(examples), 4)
        self.assertIn("blank tab", instructions)
        for block in examples:
            for line in block.strip().splitlines():
                self.check(line, allowed=".setFiles(" not in line)
        self.check('await chrome.paste("First\\nSecond"); ' + SCREEN, allowed=True)
        self.check('await chrome.pressKey("super+shift+g"); ' + SCREEN, allowed=True)
        self.check(None, "mcp__applydesk__begin_job", allowed=True)
        self.check(None, "mcp__cua_repl__turn_ended", allowed=True)

    def test_the_configured_command_starts_the_guard(self):
        self.assertIn(".codex/vision_guard.py", self.command)
        self.check(SCREEN, allowed=True, launch=True)
        self.check('await chrome.typeText("private-value\\n"); ' + SCREEN, launch=True)

    def test_only_the_standalone_client_documentation_reload_is_permitted(self):
        """Compaction must work without adding any browser access to the reload."""
        restore = "await cua.rewriteDocumentation()"
        self.check(restore, allowed=True)
        self.check(restore + "; await browser.tabs.list()")
        self.check('await cua.rewriteDocumentation("private-value")')

    def test_extension_actions_are_checked_against_the_same_tab(self):
        """Reject inspection, indirect argument values, hidden input and unchecked navigation."""
        shot = f"await {TAB}.getScreenshot()"
        self.check(f"await {TAB}.click([14,18]); {shot}", allowed=True)
        self.check(f"await {OTHER}.click([14,18]); {shot}")
        self.check(f"await {TAB}.click([14,18])")
        for action in ('click(3)', 'pressKey(null,"Tab")', 'paste(1,"x")', 'getAXState()',
                       'playwright.domSnapshot()', 'playwright.locator("input").click()', 'goto(url)',
                       'goto("file:///private-value")', 'goto("javascript:void(0)")', 'typeText(null,"a\\nb")',
                       'paste(null,"javascript:void(0)")', 'typeText(null,"file:///private-value")',
                       'click([14,18]); await search.click([1,2])', 'scroll([10,10],"up",90)'):
            self.check(f"await {TAB}.{action}; {shot}")

    def test_no_browser_internal_address_can_be_entered_on_either_route(self):
        """Chrome turns about: into chrome:, and an address may begin with characters that it ignores."""
        for text in ("about:settings", "About:version", " about:inspect", "\x01about:settings", "\x01chrome:settings",
                     "\x1fjavascript:void(0)", "chrome:settings"):
            self.check(f"await chrome.paste({json.dumps(text)}); {SCREEN}")
            self.check(f"await {TAB}.paste(null,{json.dumps(text)}); await {TAB}.getScreenshot()")
        self.check(f'await {TAB}.typeText(null,"about:settings"); await {TAB}.getScreenshot()')
        for text in ("Tell me about: teamwork", "First\nSecond\tthird"):
            self.check(f"await chrome.paste({json.dumps(text)}); {SCREEN}", allowed=True)

    def test_the_native_route_cannot_name_a_file_that_is_not_staged(self):
        """The file picker and the address bar both open a path of this Mac. Answers that only contain a slash still pass."""
        for text in ("/Users/private-value/Library/Application Support/ApplyDesk/passwords.json", "/", " /etc/hosts", "\x01/etc/hosts",
                     "~", "~ ", "~/Library", "~private-value/Library", "~private-value", "..", "../../passwords.json",
                     "uploads/../../passwords.json"):
            for method in ("typeText", "paste"):
                self.check(f"await chrome.{method}({json.dumps(text)}); {SCREEN}")
        for text in ("he/him", "C/C++", "N/A", "3.8/4.0", "~5 years", "~about five years", "...", "https://example.test/jobs/1"):
            self.check(f"await chrome.typeText({json.dumps(text)}); {SCREEN}", allowed=True)

    def test_worker_handoff_checks_both_id_and_group(self):
        """The worker's job group, reported ID and reviewer screenshot must agree."""
        claim = (f'let {TAB} = await browser.user.claimTab((await browser.user.openTabs())'
                 f'.find(t => t.id === "123" && t.tabGroup === "📋 ApplyDesk {TAB}")); await {TAB}.getScreenshot()')
        self.check(claim, allowed=True)
        self.check(claim.replace("123", "unknown"))
        self.check(claim.replace("ApplyDesk " + TAB, "ApplyDesk " + OTHER))
        self.check(claim.replace("&&", "||"))
        self.check('await browser.user.claimTab("123")')
        self.check("nodeRepl.write(await browser.user.openTabs())")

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
