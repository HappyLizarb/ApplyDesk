"""Limit two Claude in Chrome tools: find may only locate the resume field, and uploads may only send a saved resume.

A job page can contain text written to mislead the agent. These checks run outside the agent, so such text
cannot get another file, such as saved passwords, onto a website.
"""

import json
import os
import sys
from pathlib import Path

CHROME = "mcp__claude-in-chrome__"
QUERY = "resume file upload input"
DEFAULT_DATA_DIR = Path.home() / "Library/Application Support/ApplyDesk"
REFUSAL = (f'Refused. Call find or file_upload on its own, not in a batch. find accepts only the exact query "{QUERY}". '
           "file_upload accepts only the resume path that begin_job returned.")


def saved_resumes():
    """The original files the user chose on ApplyDesk's Profile page."""
    documents = Path(os.environ.get("APPLYDESK_DATA_DIR") or DEFAULT_DATA_DIR) / "documents"
    return {json.loads(entry.read_text(encoding="utf-8"))["path"] for entry in documents.glob("*/.location")}


def allowed(call):
    """Check one browser call; a batch may not carry either limited tool."""
    name, data = call["tool_name"].removeprefix(CHROME), call["tool_input"]
    if name == "find":
        return data.get("query") == QUERY
    if name == "file_upload":
        paths = data["paths"]
        return isinstance(paths, list) and bool(paths) and not data.get("files") and set(paths) <= saved_resumes()
    if name == "browser_batch":
        actions = data["actions"]
        actions = json.loads(actions) if isinstance(actions, str) else actions
        return all(action["name"].rsplit("__", 1)[-1] not in {"find", "file_upload"} for action in actions)
    return False


if __name__ == "__main__":
    try:
        permitted = allowed(json.load(sys.stdin))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        permitted = False
    if not permitted:
        print(REFUSAL, file=sys.stderr)
        sys.exit(2)  # Claude Code blocks the call and shows Claude this message.
