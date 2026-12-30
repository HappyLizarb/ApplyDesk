"""A real loopback app server with a published launch file, as the MCP helper finds a running app."""

import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

import anyio
from mcp.client import Client

from applydesk.lifecycle import LocalInstance
from applydesk.server import AppServer
from applydesk.workspace import Workspace
from test_employer_accounts import MemorySecrets


def run_client(self, target, steps):
    """Open an MCP client on target and return what steps(client) returns."""
    async def session():
        async with Client(target) as client:
            return await steps(client)
    return anyio.run(session)


class AgentServerFixture(unittest.TestCase):
    def setUp(self):
        """Serve a synthetic workspace and hold its launch file lock the way run.py does."""
        self.temporary = tempfile.TemporaryDirectory(prefix="applydesk-agent-test-")
        self.root = Path(self.temporary.name)
        self.instance = LocalInstance(self.root)
        self.workspace = Workspace(self.root, secrets=MemorySecrets())
        self.server = AppServer(self.workspace)
        # Shutting down waits for the serving loop's next look, which by default comes only every half second.
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.instance.publish(self.server.launch_url)

    def tearDown(self):
        """Stop the listener before releasing the database and the launch file lock."""
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()
        self.workspace.close()
        self.instance.close()
        self.temporary.cleanup()

    def raw(self, method, path, body=None, headers=None):
        """One request with exactly these headers, a forged Host among them; returns the status, the headers and the body."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def send(self, method, path, body=None, headers=None):
        """The status and the reply of one request, parsed when it is JSON."""
        status, _, content = self.raw(method, path, body, headers)
        try:
            return status, json.loads(content)
        except ValueError:
            return status, content

    def window(self, method, path, data=None, **headers):
        """A request as the app's own window sends it; a named header replaces its default, and text is sent as written."""
        defaults = {"Content-Type": "application/json", "X-ApplyDesk": "1", "Origin": self.server.origin,
                    "Cookie": "sidebar=hidden; applydesk=" + self.server.token}
        body = data if data is None or isinstance(data, str) else json.dumps(data)
        return self.send(method, path, body, {**defaults, **headers})
