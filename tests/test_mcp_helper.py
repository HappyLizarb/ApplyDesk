"""The stdio MCP helper lists the catalog and forwards calls to a real running app server."""

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from mcp.client.stdio import StdioServerParameters

from agent_server_helpers import AgentServerFixture, run_client
from applydesk.mcp_helper import AppConnection, INSTRUCTIONS, ToolFailure, build_server
from applydesk.tool_catalog import AGENT_DEFINITIONS, READ_ONLY_TOOLS


class McpHelperTests(AgentServerFixture):
    def setUp(self):
        """Connect a helper to the fixture's data folder."""
        super().setUp()
        self.connection = AppConnection(self.root)

    run_client = run_client

    def test_lists_exactly_the_agent_catalog_with_strict_schemas(self):
        tools = self.run_client(build_server(self.connection), lambda client: client.list_tools()).tools
        self.assertEqual([tool.name for tool in tools], list(AGENT_DEFINITIONS))
        self.assertTrue(all(tool.input_schema["additionalProperties"] is False for tool in tools))
        schema = next(tool.input_schema for tool in tools if tool.name == "read_document")
        self.assertEqual(schema["required"], ["document_id"])
        self.assertEqual({tool.name for tool in tools if tool.annotations.read_only_hint}, READ_ONLY_TOOLS)

    def test_instructions_and_data_folder_suit_any_agent(self):
        """Some agents read only 512 characters, and some pass ${VARIABLES} through unexpanded."""
        self.assertLessEqual(len(INSTRUCTIONS.split("\n\n")[0]), 512)
        self.assertIn("Never write or send email", INSTRUCTIONS)
        result = subprocess.run([sys.executable, "-m", "applydesk.mcp_helper", "--data-dir", "${APPLYDESK_DATA_DIR:-}"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("full path", result.stderr)

    def test_forwards_calls_under_one_helper_session(self):
        with patch.object(self.workspace.agent, "call", wraps=self.workspace.agent.call) as call:
            result = self.run_client(build_server(self.connection), lambda client: client.call_tool("workspace_overview", {}))
        call.assert_called_once_with(self.connection.session_id, "workspace_overview", {})
        self.assertFalse(result.is_error)
        self.assertEqual(set(json.loads(result.content[0].text)), {"jobs", "documents", "application_runs", "open_run"})

    def test_app_refusals_and_unknown_tools_become_tool_errors(self):
        agreement = {"facts": [{"text": "Yes", "kind": "application_agreement", "basis": "Guess"}], "retract_ids": []}
        async def steps(client):
            return [await client.call_tool("record_facts", agreement), await client.call_tool("run_applications", {})]
        refused, unknown = self.run_client(build_server(self.connection), steps)
        self.assertTrue(refused.is_error)
        self.assertIn("supported fact kind", refused.content[0].text)
        self.assertTrue(unknown.is_error)
        self.assertIn("unavailable", unknown.content[0].text)
        self.assertEqual(self.workspace.profile()["chat_evidence"], [])

    def test_stale_or_missing_launch_files_report_that_the_app_is_closed(self):
        """Neither file yields an address; the background start is stubbed so no real app launches."""
        with patch("applydesk.mcp_helper.start_in_background", return_value=None) as start:
            with self.assertRaisesRegex(ToolFailure, "not running"):
                AppConnection(self.root / "missing").call("workspace_overview", {})
            self.instance.close()
            with self.assertRaisesRegex(ToolFailure, "not running"):
                self.connection.call("workspace_overview", {})
        self.assertEqual(start.call_count, 2)

    def test_closed_app_is_started_in_the_background_without_its_window(self):
        """A call to a closed app launches it with --no-open, detached, and uses it once its address appears."""
        closed, address = AppConnection(self.root / "closed"), ("http://127.0.0.1:1", "token")
        with patch("applydesk.app_launch.sys.platform", "darwin"), patch("applydesk.app_launch.subprocess.Popen") as launch, \
                patch.object(AppConnection, "published", side_effect=[None, None, address]), patch("applydesk.app_launch.time.sleep"):
            self.assertEqual(closed.endpoint(), address)
        command = launch.call_args.args[0]
        self.assertTrue(command[0].endswith("Start ApplyDesk.command"))
        self.assertEqual(command[1:], ["--no-open", "--data-dir", str(self.root / "closed")])
        self.assertTrue(launch.call_args.kwargs["start_new_session"])

    def test_a_launch_that_never_publishes_reports_that_the_app_is_closed(self):
        with patch("applydesk.app_launch.sys.platform", "darwin"), patch("applydesk.app_launch.subprocess.Popen") as launch, \
                patch("applydesk.app_launch.START_WAIT", 0), self.assertRaisesRegex(ToolFailure, "could not be started"):
            AppConnection(self.root / "closed").call("workspace_overview", {})
        launch.assert_called_once()

    def test_stdio_process_serves_tools_with_a_clean_protocol_stream(self):
        """Run the checkout's module directly with the same import settings as the source launcher."""
        args = ["-E", "-s", "-B", "-m", "applydesk.mcp_helper", "--data-dir", str(self.root)]
        params = StdioServerParameters(command=sys.executable, args=args, cwd=Path(__file__).resolve().parents[1])

        async def steps(client):
            """Check both protocol discovery and a forwarded tool call."""
            return len((await client.list_tools()).tools), await client.call_tool("workspace_overview", {})
        count, result = self.run_client(params, steps)
        self.assertEqual(count, len(AGENT_DEFINITIONS))
        self.assertFalse(result.is_error)
