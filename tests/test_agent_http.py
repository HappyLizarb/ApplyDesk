"""The MCP helper endpoint accepts only bearer-token loopback calls and returns tool errors as JSON."""

import json
import uuid

from agent_server_helpers import AgentServerFixture


class AgentHttpTests(AgentServerFixture):
    def post(self, tool, body=b"{}", headers=None, omit=()):
        """Send a helper-shaped request; headers override defaults and omit removes them."""
        defaults = {"Authorization": "Bearer " + self.server.token, "Content-Type": "application/json",
                    "X-ApplyDesk-Session": uuid.uuid4().hex}
        request_headers = {key: value for key, value in {**defaults, **(headers or {})}.items() if key not in omit}
        return self.send("POST", "/api/agent/" + tool, body, request_headers)

    def test_helper_call_returns_the_tool_result(self):
        status, body = self.post("workspace_overview")
        self.assertEqual(status, 200)
        self.assertEqual(set(body["result"]), {"jobs", "documents", "application_runs", "open_run"})

    def test_calls_without_helper_credentials_are_refused(self):
        cases = {"no token": ({}, ("Authorization",)), "wrong token": ({"Authorization": "Bearer wrong"}, ()),
                 "browser origin": ({"Origin": self.server.origin}, ()),
                 "browser cookie": ({"Cookie": "applydesk=" + self.server.token}, ("Authorization",)),
                 "non-ASCII token": ({"Authorization": "Bearer caf\u00e9"}, ()),
                 "rebound host": ({"Host": "attacker.example:%d" % self.server.server_port}, ()),
                 "missing session": ({}, ("X-ApplyDesk-Session",)), "bad session": ({"X-ApplyDesk-Session": "x"}, ())}
        for label, (headers, omit) in cases.items():
            with self.subTest(label):
                status, body = self.post("workspace_overview", headers=headers, omit=omit)
                self.assertEqual(status, 403)
                self.assertNotIn(self.server.token, json.dumps(body))

    def test_bad_requests_return_tool_errors(self):
        cases = {"unknown tool": ("run_applications", b"{}", {}), "bad JSON": ("workspace_overview", b"{", {}),
                 "array body": ("workspace_overview", b"[]", {}), "extra field": ("workspace_overview", b'{"x": 1}', {}),
                 "form body": ("workspace_overview", b"{}", {"Content-Type": "text/plain"})}
        for label, (tool, body, headers) in cases.items():
            with self.subTest(label):
                status, reply = self.post(tool, body, headers)
                self.assertEqual(status, 400)
                self.assertTrue(reply["error"])

    def test_closing_app_refuses_further_calls(self):
        self.workspace.agent.close()
        status, body = self.post("workspace_overview")
        self.assertEqual(status, 409)
        self.assertIn("closing", body["error"])
