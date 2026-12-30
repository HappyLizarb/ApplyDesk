"""Codex project hook. Check literal Computer Use calls without running or logging their contents."""

import json
import re
import runpy
import sys
from pathlib import Path

# Load only the installed sibling policy, even under python -I.
policy = runpy.run_path(str(Path(__file__).with_name("tab_guard.py")))

# A single native action followed by its screenshot, using only literal JSON arguments.
BIND = 'const chrome = await cua.getApp("com.google.Chrome")'
SCREEN = "await chrome.getScreenshot()"
ACTION = re.compile(r"await chrome\.(click|scroll|typeText|paste|pressKey)\((.*)\);\s*await chrome\.getScreenshot\(\)")
KEYS = {"super+l", "super+t", "super+w", "super+a", "super+shift+g", "Return", "Escape", "BackSpace", "Delete"}
REFUSAL = "Use the literal Chrome calls in agent/AGENTS.md with fresh screenshots and the current job's staged files."


def local_path(value):
    """Whether the native file picker, or the address bar, would take this text for a file or folder of this Mac."""
    text = value.strip("".join(map(chr, range(33))))
    return bool(text.startswith("/") or re.match(r"~([a-z_][^/\s]*)?(/|$)", text, re.IGNORECASE) or ".." in text.split("/"))


def visible_action(code):
    """Permit one Chrome binding, a screenshot, or a checked action with a fresh screenshot."""
    code = code.strip().removesuffix(";")
    if code in (BIND, SCREEN, "await cua.rewriteDocumentation()") or policy["extension_action"](code):
        return True
    match = ACTION.fullmatch(code)
    if not match:
        return False
    method, arguments = match.groups()
    args = json.loads("[" + arguments + "]")
    if method in ("click", "scroll"):
        return policy["position_args"](method, args)
    if len(args) != 1 or not isinstance(args[0], str):
        return False
    value = args[0]
    if method == "pressKey":
        return value in KEYS
    # The native picker reports no file to check, so a path is checked as it is entered.
    return policy["safe_text"](method, value) and (not local_path(value) or policy["staged"](value))


def allowed(event):
    """Keep ApplyDesk and client cleanup available. Reject other MCP paths to the page."""
    name = event["tool_name"]
    if name.startswith("mcp__applydesk__") or name == "mcp__cua_repl__turn_ended":
        return True
    return name == "mcp__cua_repl__js" and visible_action(event["tool_input"]["code"])


if __name__ == "__main__":
    try:
        if allowed(json.load(sys.stdin)):
            sys.exit(0)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        pass
    print(REFUSAL, file=sys.stderr)
    sys.exit(2)
