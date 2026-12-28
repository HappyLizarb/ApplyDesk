"""Requests a website, another device or a guessing program could send are refused."""

import http.client
import json
import socket
from unittest.mock import patch

from agent_server_helpers import AgentServerFixture
from applydesk import document_import, window_ticket
from applydesk.window_ticket import window_url


class RemoteAccessTests(AgentServerFixture):
    def request(self, method, path, headers=None, body=None):
        """Send exact headers, including a forged Host, and return the status, headers and body."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.putrequest(method, path, skip_host=True)
        for key, value in {"Host": self.server.origin.removeprefix("http://"), **(headers or {})}.items():
            connection.putheader(key, value)
        if body is not None:
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_the_server_listens_only_on_this_mac(self):
        self.assertEqual(self.server.socket.getsockname()[0], "127.0.0.1")
        self.assertEqual(self.server.socket.family, socket.AF_INET)

    def test_nothing_is_served_without_the_launch_token(self):
        for path in ("/", "/app.js", "/api/state", "/api/profile/export", "/asset/x/y.pdf", "/start", "/start?token=wrong",
                     "/start?token=%C3%A9", "/../passwords.json", "/oauth/google/start", "/oauth/google/callback",
                     "/oauth/google/callback?state=guess&code=guess", "/oauth-done.js"):
            status, headers, body = self.request("GET", path)
            self.assertEqual(status, 403, path)
            self.assertNotIn("Access-Control-Allow-Origin", headers)
            self.assertNotIn(b"Python", (headers["Server"].encode() + body))

    def test_the_private_launch_address_opens_a_session(self):
        status, headers, _ = self.request("GET", self.server.launch_url.removeprefix(self.server.origin))
        self.assertEqual(status, 303)
        self.assertEqual(self.request("GET", "/api/state", {"Cookie": headers["Set-Cookie"].split(";")[0]})[0], 200)

    def test_the_window_address_works_once_and_hides_the_session_token(self):
        url = window_url(self.server.launch_url)
        self.assertNotIn(self.server.token, url)
        path = url.removeprefix(self.server.origin)
        self.assertEqual(self.request("GET", path, {"Host": "attacker.example"})[0], 403)
        status, headers, _ = self.request("GET", path)
        self.assertEqual(status, 303)
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertEqual(self.request("GET", path)[0], 403)
        self.assertEqual(self.request("GET", path, {"Cookie": headers["Set-Cookie"].split(";")[0]})[0], 303)
        forged = window_url(self.server.launch_url.replace(self.server.token, "guess")).removeprefix(self.server.origin)
        late = window_url(self.server.launch_url).removeprefix(self.server.origin)
        self.assertEqual(self.request("GET", forged)[0], 403)
        with patch.object(window_ticket.time, "time", return_value=window_ticket.time.time() + 121):
            self.assertEqual(self.request("GET", late)[0], 403)

    def test_a_renamed_host_cannot_reach_the_app_even_with_the_token(self):
        cookie, bearer = {"Cookie": "applydesk=" + self.server.token}, {"Authorization": "Bearer " + self.server.token}
        for host in ("attacker.example", f"attacker.example:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            self.assertEqual(self.request("GET", "/api/state", {**cookie, "Host": host})[0], 403)
            self.assertEqual(self.request("GET", "/start?token=" + self.server.token, {"Host": host})[0], 403)
            self.assertEqual(self.request("POST", "/api/agent/read_profile", {**bearer, "Host": host}, b"{}")[0], 403)

    def test_websites_cannot_post_or_use_the_agent_endpoint(self):
        cookie = {"Cookie": "applydesk=" + self.server.token, "Content-Type": "application/json", "X-ApplyDesk": "1"}
        for origin in ("https://attacker.example", "null", "http://127.0.0.1:1", self.server.origin + "/"):
            self.assertEqual(self.request("POST", "/api/account/password", {**cookie, "Origin": origin}, b"{}")[0], 403)
        bearer = {"Authorization": "Bearer " + self.server.token, "Content-Type": "application/json", "X-ApplyDesk-Session": "a" * 32}
        self.assertEqual(self.request("POST", "/api/agent/read_profile", bearer, b"{}")[0], 200)
        self.assertEqual(self.request("POST", "/api/agent/read_profile", {**bearer, "Origin": self.server.origin}, b"{}")[0], 403)
        for value in ("", "Bearer ", "Bearer wrong", "Bearer \u00e9", "Basic " + self.server.token):
            self.assertEqual(self.request("POST", "/api/agent/read_profile", {**bearer, "Authorization": value}, b"{}")[0], 403)
        self.assertEqual(self.request("OPTIONS", "/api/state", {"Origin": "https://attacker.example"})[0], 501)

    def test_private_files_stay_unreachable_with_a_valid_session(self):
        (self.root / "passwords.json").write_text("{}")
        cookie = {"Cookie": "applydesk=" + self.server.token}
        for path in ("/../passwords.json", "/%2e%2e/applydesk/server.py", "/..%2f..%2fpasswords.json", "/asset/../passwords.json",
                     "/asset/%2e%2e/passwords.json", "/asset//etc/passwd", "//etc/passwd"):
            self.assertIn(self.request("GET", path, cookie)[0], (400, 404), path)
        self.assertNotIn("password\":", json.dumps(self.workspace.state()))

    def test_document_renderers_run_without_network(self):
        with patch.object(document_import.os.path, "exists", return_value=True), \
                patch.object(document_import.subprocess, "run") as run:
            run.return_value.returncode = 0
            document_import.run_renderer(["renderer", "file"])
        self.assertEqual(run.call_args.args[0], ["/usr/bin/sandbox-exec", "-p", document_import.NO_NETWORK, "renderer", "file"])
