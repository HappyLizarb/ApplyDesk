"""Cursor project hook. Allow ApplyDesk and on-screen control of Google Chrome, and refuse every other MCP tool.

A job page can contain text written to mislead the agent. These checks run outside the agent, so such text
cannot open the page's structure or send a file that ApplyDesk did not stage.
"""

import json
import re
import runpy
import subprocess
import sys
from pathlib import Path

# Load the shared uploader by absolute path even under Python isolated mode.
staged = runpy.run_path(str(Path(__file__).resolve().parents[2] / "staged_upload.py"))["staged"]

# Cursor prefixes a project server with the project's position and folder.
APPLYDESK = re.compile(r"(?:project-\d+-agent-)?applydesk")
APPLYDESK_TOOLS = set("""
    application_rules begin_job disciplinary_answer employer_account end_application_run read_document read_job read_profile
    recent_mail record_account_outcome record_facts record_job_outcome record_submission refresh_job reserve_submission
    save_job start_application_run workspace_overview write_cover_letter writing_style
""".split())
COMPUTER = ("Computer Use", "cursor-computer-use")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
POINT = {"target", "x", "y", "coordinate_token"}
# Each permitted tool with the only inputs it may carry. Element and snapshot IDs come from the accessibility tree.
TOOLS = {
    "computer_apps": set(),
    "computer_check_permissions": set(),
    "computer_release_control": set(),
    "computer_wait": {"ms"},
    "computer_resolve_app": {"bundle_id"},
    "computer_screenshot": {"target"},
    "computer_click": POINT | {"button", "count"},
    "computer_move": POINT,
    "computer_scroll": POINT | {"direction", "amount"},
    "computer_type": {"target", "text"},
    "computer_key": {"target", "key"},
}
KEYS = {"cmd+l", "cmd+t", "cmd+w", "cmd+a", "cmd+shift+g", "return", "escape", "backspace", "delete"}
SCHEMES = ("javascript:", "view-source:", "devtools:", "chrome:", "chrome-extension:", "about:", "data:", "file:")
REFUSAL = ("Refused by ApplyDesk's guard. Use only ApplyDesk's tools and the Computer Use calls listed under Cursor in "
           "agent/AGENTS.md, on Google Chrome, with the current job's staged files.")


def is_chrome(pid):
    """Whether this process is the user's own Google Chrome. ApplyDesk's window is Chrome too, with its own data folder."""
    if type(pid) is not int or pid < 1:
        return False
    found = subprocess.run(["/bin/ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5)
    command = found.stdout.strip()
    return (command + " ").startswith(CHROME + " ") and "--user-data-dir" not in command


def safe_text(value):
    """Refuse implicit submission, script and browser-internal addresses, and any file that is not staged."""
    if not isinstance(value, str) or any(ord(character) < 32 or character in "\x7f\u0085\u2028\u2029" for character in value):
        return False
    if "".join(value.lower().split()).startswith(SCHEMES):
        return False
    text = value.strip()
    is_path = text.startswith("/") or re.match(r"~([a-z_][^/\s]*)?(/|$)", text, re.IGNORECASE) or ".." in text.split("/")
    return not is_path or staged(value)


def computer_action(name, data):
    """Permit one visible action on Chrome's window, never an element reference or the whole display."""
    if name not in TOOLS or not set(data) <= TOOLS[name]:
        return False
    if name == "computer_resolve_app":
        return data.get("bundle_id") == "com.google.Chrome"
    if "target" not in TOOLS[name]:
        return True
    target = data.get("target")
    if not isinstance(target, dict) or target.get("scope") != "app" or not is_chrome(target.get("pid")):
        return False
    if name == "computer_click":
        return data.get("button", "left") == "left"
    if name == "computer_type":
        return safe_text(data.get("text"))
    if name == "computer_key":
        return isinstance(data.get("key"), str) and data["key"].lower() in KEYS
    return True


def allowed(event):
    """Check one MCP call by its server and tool. Some Cursor versions leave the server out, so the tool's exact name decides."""
    server = event.get("mcp_server_name")
    name = event["tool_name"].removeprefix("MCP:")
    if name in APPLYDESK_TOOLS if server is None else APPLYDESK.fullmatch(server):
        return True
    data = event["tool_input"]
    data = json.loads(data) if isinstance(data, str) else data
    return server in (None, *COMPUTER) and computer_action(name, data)


if __name__ == "__main__":
    try:
        permitted = allowed(json.load(sys.stdin))
    except Exception:  # Whatever went wrong, the call is not let through.
        permitted = False
    print(json.dumps({"permission": "allow"} if permitted else
                     {"permission": "deny", "user_message": REFUSAL, "agent_message": REFUSAL}))
