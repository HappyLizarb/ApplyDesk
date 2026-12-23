"""Authority for the agent's tool calls that arrive through the local MCP helper."""

import re
import threading

from .agent_tools import AgentTools
from .hub_runs import HubRuns

# The helper generates one random hex ID per agent connection.
SESSION_ID = re.compile(r"[0-9a-f]{32}")


class AgentEngine:
    """Run each tool call for the helper session that made it, one call at a time."""

    def __init__(self, workspace):
        self.w = workspace
        self.stop = threading.Event()
        self.calls = threading.Lock()  # One call at a time keeps each check-and-record step atomic.
        self.session_id = ""  # The helper session of the latest call.
        self.runs = HubRuns(self)
        self.tools = AgentTools(self)

    def call(self, session_id, name, data):
        """Check the calling helper session, then run its tool call."""
        if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
            raise PermissionError("Connect through the ApplyDesk MCP helper.")
        with self.calls:
            self.check_active()
            self.session_id = session_id
            return self.tools.call(session_id, name, data)

    def check_active(self):
        """Refuse tool calls once ApplyDesk is closing."""
        if self.stop.is_set():
            raise InterruptedError("ApplyDesk is closing. No further changes were saved.")

    def quit(self):
        """The user quit ApplyDesk: refuse further tool calls and end the open run as stopped by them."""
        self.stop.set()
        self.runs.quit()

    def close(self):
        """Refuse further tool calls and let the Mac sleep again."""
        self.stop.set()
        self.runs.close()
