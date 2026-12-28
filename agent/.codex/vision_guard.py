"""Codex project hook. Check literal Computer Use calls without running or logging their contents."""

import json
import re
import sys

# A single native action followed by its screenshot, using only literal JSON arguments.
BIND = 'const chrome = await cua.getApp("com.google.Chrome")'
SCREEN = "await chrome.getScreenshot()"
ACTION = re.compile(r"await chrome\.(click|scroll|typeText|paste|pressKey)\((.*)\);\s*await chrome\.getScreenshot\(\)")
KEYS = {"super+l", "super+t", "super+w", "super+a", "super+shift+g", "Return", "Escape", "BackSpace", "Delete"}
REFUSAL = "Use native Chrome screenshots and visible coordinates only. Follow agent/AGENTS.md or stop if unavailable."


def visible_action(code):
    """Permit one Chrome binding, a screenshot, or a checked action with a fresh screenshot."""
    code = code.strip().removesuffix(";")
    if code in (BIND, SCREEN):
        return True
    match = ACTION.fullmatch(code)
    if not match:
        return False
    method, arguments = match.groups()
    args = json.loads("[" + arguments + "]")
    if method in ("click", "scroll"):
        if not args or not isinstance(args[0], list) or len(args[0]) != 2:
            return False
        if not all(type(n) is int and n >= 0 for n in args[0]):
            return False
        if method == "click":
            return len(args) == 1
        return (len(args) == 3 and args[1] in ("up", "down", "left", "right")
                and type(args[2]) is int and 1 <= args[2] <= 5)
    if len(args) != 1 or not isinstance(args[0], str):
        return False
    value = args[0]
    if method == "pressKey":
        return value in KEYS
    if method == "typeText" and any(ord(character) < 32 for character in value):
        return False  # Use paste for multiline prose. Typing a newline can send the form.
    # Reject script and browser-internal addresses in text and paste calls.
    compact = "".join(value.lower().split())
    return not compact.startswith(("javascript:", "view-source:", "devtools:", "chrome:", "chrome-extension:", "data:", "file:"))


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
