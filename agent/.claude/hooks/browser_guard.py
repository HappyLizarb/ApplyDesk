"""Limit two Claude in Chrome tools: find may only locate an upload field, and file_upload may only send a file staged for a job in progress.

A job page can contain text written to mislead the agent. These checks run outside the agent, so such text
cannot get another file, such as saved passwords, onto a website.
"""

import contextlib
import hashlib
import json
import sqlite3
import os
import sys
from pathlib import Path

CHROME = "mcp__claude-in-chrome__"
QUERIES = ("resume file upload input", "transcript file upload input", "cover letter file upload input")
# The tools that settings.json turns off because they read or script a page. A batch must not bring them back.
PAGE_TOOLS = {"read_page", "get_page_text", "form_input", "javascript_tool", "read_console_messages", "read_network_requests"}
DEFAULT_DATA_DIR = Path.home() / "Library/Application Support/ApplyDesk"
REFUSAL = ("Refused. Call find or file_upload on its own, not in a batch. find accepts only these queries: "
           + ", ".join(f'"{query}"' for query in QUERIES) + ". file_upload accepts only one file path, exactly as "
           "begin_job, refresh_job or write_cover_letter returned it for a job in progress. A batch may not carry a tool that "
           "this folder turns off.")


def staged(path):
    """Only a file the open run lists for one of its jobs in progress, still holding the bytes ApplyDesk staged; nothing else decides."""
    source = Path(path)
    # Only the full path as ApplyDesk resolved it: never a relative one, one with `..`, or one that now leads through a link.
    if str(source.resolve()) != path:
        return False
    root = Path(os.environ.get("APPLYDESK_DATA_DIR") or DEFAULT_DATA_DIR).resolve()
    uri = (root / "workspace.sqlite").as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("SELECT data FROM records WHERE kind='application_run' AND json_extract(data,'$.status')='running'")
        for row in rows:
            # Each job in progress has its own entry and its own folder of copies, so a path belongs to one job.
            for entry in (json.loads(row[0]).get("in_progress") or {}).values():
                digest = (entry.get("upload_hashes") or {}).get(path)
                if digest:
                    return hashlib.sha256(source.read_bytes()).hexdigest() == digest
    return False


def allowed(call):
    """Check one browser call; a batch may not carry either limited tool."""
    name, data = call["tool_name"].removeprefix(CHROME), call["tool_input"]
    if name == "find":
        return data.get("query") in QUERIES
    if name == "file_upload":
        paths = data.get("paths")
        # One path a call, and no file contents sent in a path's place.
        return (isinstance(paths, list) and len(paths) == 1 and isinstance(paths[0], str) and not data.get("files")
                and staged(paths[0]))
    if name == "browser_batch":
        actions = data["actions"]
        actions = json.loads(actions) if isinstance(actions, str) else actions
        # However a name is spelled: neither limited tool, no batch inside a batch, and no page tool.
        barred = {"find", "file_upload", "browser_batch", *PAGE_TOOLS}
        return all(action["name"].rsplit("__", 1)[-1].strip().lower() not in barred for action in actions)
    return False


if __name__ == "__main__":
    try:
        permitted = allowed(json.load(sys.stdin))
    except Exception:  # Whatever went wrong, the call is not let through.
        permitted = False
    if not permitted:
        print(REFUSAL, file=sys.stderr)
        sys.exit(2)  # Claude Code blocks the call and shows Claude this message.
