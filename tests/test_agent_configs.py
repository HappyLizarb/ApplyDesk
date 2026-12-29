"""Exercise project MCP commands and a standalone client against an isolated ApplyDesk service."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from mcp.client.stdio import StdioServerParameters

from agent_server_helpers import AgentServerFixture, run_client
from applydesk.tool_catalog import AGENT_DEFINITIONS
from hub_fixture import DESCRIPTION
from workspace_fixture import stored_document

AGENT = Path(__file__).resolve().parents[1] / "agent"


class AgentConfigTests(AgentServerFixture):
    run_client = run_client

    def entries(self):
        """Read each client's project configuration, including Claude Code's .mcp.json."""
        codex = tomllib.loads((AGENT / ".codex/config.toml").read_text())
        self.assertFalse(codex["features"]["shell_tool"])
        self.assertTrue(codex["features"]["computer_use"])
        for feature in ("browser_use", "browser_use_external"):
            self.assertTrue(codex["features"][feature])
        self.assertTrue(codex["plugins"]["chrome@openai-bundled"]["enabled"])
        self.assertFalse(codex["plugins"]["browser@openai-bundled"]["enabled"])
        for feature in ("browser_use_full_cdp_access", "in_app_browser"):
            self.assertFalse(codex["features"][feature])
        self.assertEqual(set(codex["mcp_servers"]["applydesk"]["env_vars"]), {"APPLYDESK_PYTHON", "APPLYDESK_DATA_DIR"})
        yield "codex", codex["mcp_servers"]["applydesk"]
        for name in (".mcp.json", ".cursor/mcp.json", ".agents/mcp_config.json"):
            yield name, json.loads((AGENT / name).read_text())["mcpServers"]["applydesk"]

    def client_params(self, entry):
        """Run the configured command against only this fixture's loopback service."""
        env = {"APPLYDESK_PYTHON": sys.executable, "APPLYDESK_DATA_DIR": str(self.root)}
        return StdioServerParameters(command=entry["command"], args=entry["args"], cwd=AGENT, env=env)

    def test_every_agents_command_reaches_the_running_app(self):
        """Start each command in the agent folder and read the same workflow and synthetic tracker."""
        job = self.workspace.store.add_job("https://example.test/jobs/one")

        async def steps(client):
            """Use a single client connection from discovery through the first workspace read."""
            tools = (await client.list_tools()).tools
            rules = await client.call_tool("application_rules", {"topic": "workflow"})
            forms = await client.call_tool("application_rules", {"topic": "forms"})
            overview = await client.call_tool("workspace_overview", {})
            results = [json.loads(r.content[0].text) for r in (rules, forms, overview)]
            return [tool.name for tool in tools], *results

        for name, entry in self.entries():
            with self.subTest(agent=name):
                tools, workflow, forms, tracker = self.run_client(self.client_params(entry), steps)
                self.assertEqual(tools, list(AGENT_DEFINITIONS))
                self.assertEqual(workflow["topic"], "workflow")
                self.assertIn("## Screen only", workflow["rules"])
                self.assertEqual([item["id"] for item in tracker["jobs"]], [job["id"]])
                self.assertIn("## Before submitting", forms["rules"])
                self.assertIn("native Computer Use", workflow["rules"])
                self.assertIn("file picker", forms["rules"])
                self.assertNotIn("file upload input", forms["rules"])

    def test_codex_and_claude_share_one_login_across_drafts(self):
        """The two real MCP launch commands share a synthetic employer account across separate runs."""
        profile = self.workspace.profile()
        profile["identity"].update(legal_name="Alex Test", email="alex@example.test")
        self.workspace.save_profile({**profile, "confirmed": True})
        stored_document(self.workspace.docs, "resume", "resume")
        self.workspace.resumes.add("resume")
        entries = dict(self.entries())
        for name, action in (("codex", "create_account"), (".mcp.json", "sign_in")):
            with self.subTest(client=name):
                self.run_client(self.client_params(entries[name]), lambda client: self.draft(client, action))
        self.assertEqual(len(self.workspace.store.all("employer_account")), 1)
        self.assertEqual(self.workspace.store.all("submission_attempt"), [])

    async def draft(self, client, action):
        """Simulate a portal accepting the credentials, then a profile edit during the same visit."""
        async def call(name, **data):
            """Decode an expected successful MCP call without including credentials in test output."""
            result = await client.call_tool(name, data)
            self.assertFalse(result.is_error, name)
            return json.loads(result.content[0].text)

        await call("application_rules", topic="workflow")
        await call("application_rules", topic="forms")
        site = "https://careers.example.test"
        job = await call("save_job", company="Example Co", title="Engineer", url=f"{site}/jobs/{action}", description=DESCRIPTION)
        run = await call("start_application_run", request="Fill one draft.", count=1, mode="fill_only", locations=[])
        scope = {"run_id": run["id"], "job_id": job["job_id"]}
        brief = await call("begin_job", **scope, resume_id="resume")
        self.assertEqual(brief["account"]["status"], "missing" if action == "create_account" else "confirmed")
        login = {**scope, "sign_in_url": site, "action": action}
        self.assertTrue((await call("employer_account", **login, max_length=None))["password"])
        self.assertEqual((await call("record_account_outcome", **login, outcome="confirmed"))["status"], "confirmed")
        fact = {"text": f"Test preference for {action}", "kind": "preference", "basis": "Applicant reply"}
        await call("record_facts", facts=[fact], retract_ids=[])
        draft = {**scope, "outcome": "filled", "note": "Reviewed."}
        stale = await client.call_tool("record_job_outcome", draft)
        self.assertTrue(stale.is_error)
        self.assertIn("refresh_job", stale.content[0].text)
        fresh = await call("refresh_job", **scope)
        self.assertGreater(fresh["applicant"]["revision"], brief["applicant"]["revision"])
        self.assertEqual((await call("record_job_outcome", **draft))["run"]["filled_count"], 1)

    def test_standalone_client_can_choose_a_workspace_from_another_directory(self):
        """A client using absolute paths can override the inherited workspace without changing directories."""
        # An unexpanded path must fail validation if the explicit data folder is ignored.
        env = {"APPLYDESK_PYTHON": sys.executable, "APPLYDESK_DATA_DIR": "${WORKSPACE}"}
        params = StdioServerParameters(command=str(AGENT / "start.sh"), cwd=self.root, env=env,
                                       args=["--mcp", "--data-dir", str(self.root)])
        result = self.run_client(params, lambda client: client.call_tool("read_profile", {}))
        self.assertFalse(result.is_error)
        self.assertIn("identity", json.loads(result.content[0].text))
        self.assertTrue(self.workspace.agent.session_id)

    def test_other_agents_get_the_same_limits_in_writing(self):
        """Check the shared instructions and client-specific tool restrictions."""
        rules = (AGENT / "AGENTS.md").read_text()
        for phrase in ("application_rules", "screenshots only", "accessibility tree", "Never use a shell", "one job at a time",
                       "`begin_job`, `refresh_job` or `write_cover_letter` return", "Never write or send email"):
            self.assertIn(phrase, rules)
        for source in ("AGENTS.md", ".claude/skills/applydesk/SKILL.md"):
            guidance = " ".join((AGENT / source).read_text().split())
            self.assertIn("Create an employer account only when required", guidance)
            self.assertIn("Ask the user before starting password recovery", guidance)
        denied = json.loads((AGENT / "antigravity-settings.json").read_text())["permissions"]["deny"]
        self.assertIn("command(*)", denied)
        self.assertIn("Shell", json.loads((AGENT / ".cursor/hooks.json").read_text())["hooks"]["preToolUse"][0]["matcher"])

    def test_the_workflow_rules_list_exactly_the_tools_and_forbid_email(self):
        """An agent learns what each tool is for from this list, so it names no tool that is missing and misses none."""
        workflow = (AGENT.parent / "applydesk/rules/workflow.md").read_text(encoding="utf-8")
        listed = workflow.split("\n## Tools\n")[1].split("\n## ")[0].splitlines()
        names = [name for line in listed if line.startswith("- ") for name in re.findall(r"`(\w+)`", line.split(":")[0])]
        self.assertEqual(sorted(names), sorted(AGENT_DEFINITIONS))
        self.assertIn("\n## Email\n", workflow)
        self.assertIn("Never write, send, reply to, forward, delete or change any email", workflow)

    def start(self, home, **environment):
        """Run start.sh from a copy of the repository layout, with `open` replaced, and report what the agent sees."""
        folder = self.root / "copy/agent"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(AGENT / "start.sh", folder)
        tools = self.root / "tools"
        tools.mkdir(exist_ok=True)
        (tools / "open").write_text(f'#!/bin/zsh\nprint -r -- "$1" >> "{self.root}/opened"\n')
        (tools / "open").chmod(0o755)
        (self.root / "opened").unlink(missing_ok=True)
        done = subprocess.run([folder / "start.sh", "/bin/zsh", "-fc", 'print -r -- "$APPLYDESK_PYTHON|$APPLYDESK_DATA_DIR"'],
                              env={"HOME": str(home), "PATH": f"{tools}{os.pathsep}/usr/bin:/bin", **environment}, capture_output=True, text=True, timeout=20)
        return done.returncode, done.stdout.strip(), (self.root / "opened").exists()

    def test_start_script_prefers_the_checkout_and_honors_explicit_overrides(self):
        """Starting an agent must never open a different build or change the selected data folder."""
        home, source_python = self.root / "home", self.root.resolve() / "copy/.venv/bin/python"
        home.mkdir()
        data = f"{home}/Library/Application Support/ApplyDesk"
        self.assertEqual(self.start(home), (1, "", False))
        source_python.parent.mkdir(parents=True)
        source_python.symlink_to(sys.executable)
        self.assertEqual(self.start(home), (0, f"{source_python}|{data}", False))
        (home / "Applications/ApplyDesk.app").mkdir(parents=True)
        installed = home / "Library/Application Support/ApplyDesk-venv/bin/python"
        installed.parent.mkdir(parents=True)
        installed.symlink_to(sys.executable)
        self.assertEqual(self.start(home), (0, f"{source_python}|{data}", False))
        self.assertEqual(self.start(home, APPLYDESK_PYTHON=str(installed), APPLYDESK_DATA_DIR="/test copy"),
                         (0, f"{installed}|/test copy", False))
        source_python.unlink()
        self.assertEqual(self.start(home), (0, f"{installed}|{data}", False))
