"""Allow only literal, screenshot-checked actions on named Chrome extension tabs."""

import json
import re
import runpy
from pathlib import Path
from urllib.parse import urlsplit

# Load the shared uploader by absolute path even under Python isolated mode.
staged = runpy.run_path(str(Path(__file__).resolve().parents[1] / "staged_upload.py"))["staged"]
JOB = r"j[0-9a-f]{32}"
TAB = rf"(?:{JOB}|search)"
SHOT = r"await (\w+)\.getScreenshot\(\)"
ACTION = re.compile(rf"await ({TAB})\.(click|scroll|typeText|paste|pressKey|goto|reload|back)\((.*)\);\s*{SHOT}")
NEW = re.compile(rf"let ({TAB}) = await browser\.tabs\.new\(\);\s*nodeRepl\.write\(\1\.id\)")
RESUME = re.compile(rf'let ({JOB}) = await browser\.tabs\.get\("[0-9]{{1,24}}"\);\s*{SHOT}')
WORKER = re.compile(rf'await browser\.nameSession\("📋 ApplyDesk {JOB}"\)')
# Match the worker's tab ID and job-specific Chrome group. Never claim by title or URL alone.
HANDOFF = re.compile(
    rf'let ({JOB}) = await browser\.user\.claimTab\(\(await browser\.user\.openTabs\(\)\)'
    rf'\.find\(t => t\.id === "[0-9]{{1,24}}" && t\.tabGroup === "📋 ApplyDesk \1"\)\);\s*{SHOT}'
)
LIFECYCLE = re.compile(rf'await ({TAB})\.(?:close\(\)|markHandoff\(\)|requestUserTakeover\("(?:authentication|captcha|user_requested|other)"\))')
# A chooser is opened by a visible click on this job's own tab, never a selector.
CHOOSE = re.compile(
    rf'let \[pick_({JOB})\] = await Promise\.all\(\[\1\.playwright\.waitForEvent\("filechooser",'
    rf'\s*\{{timeout:10000\}}\),\s*\1\.click\(\[(\d{{1,5}}),(\d{{1,5}})\]\)\]\);\s*{SHOT}'
)
ATTACH = re.compile(rf"await pick_({JOB})\.setFiles\(\[(.*)\]\);\s*{SHOT}")
SETUP = {
    'const browser = await cua.getBrowser({id:"chrome"})',
    'await browser.nameSession("📋 ApplyDesk")',
    'nodeRepl.write((await browser.user.openTabs()).length)',
    'nodeRepl.write((await browser.tabs.list()).length)',
    'nodeRepl.write(await agent.documentation.get("file-uploads"))',
    'nodeRepl.write(await agent.documentation.get("chrome-file-upload-troubleshooting"))',
    'nodeRepl.write(await agent.documentation.get("browser-troubleshooting"))',
}


def position_args(method, args):
    """Allow a single click or a bounded scroll at one screenshot coordinate."""
    if not args or not isinstance(args[0], list) or len(args[0]) != 2:
        return False
    if not all(type(n) is int and 0 <= n <= 99999 for n in args[0]):
        return False
    if method == "click":
        return len(args) == 1
    return (len(args) == 3 and args[1] in ("up", "down", "left", "right")
            and type(args[2]) is int and 1 <= args[2] <= 5)


def safe_text(method, value):
    """For both routes, avoid implicit submission and script or browser-internal addresses."""
    if method == "typeText" and any(ord(character) < 32 for character in value):
        return False
    # Without the spaces, line breaks and control characters that an address may contain or begin with.
    compact = "".join(character for character in value.lower() if character > " " and not character.isspace())
    return not compact.startswith(("javascript:", "view-source:", "devtools:", "chrome:", "chrome-extension:", "about:",
                                   "data:", "file:"))


def tab_args(method, args):
    """Validate literal arguments before allowing any browser-side operation."""
    if method in ("reload", "back"):
        return not args
    if method == "goto":
        if len(args) != 1 or not isinstance(args[0], str) or not args[0].startswith("https://"):
            return False
        url = urlsplit(args[0])
        return bool(url.hostname and url.username is None and not any(c.isspace() for c in args[0]))
    if method in ("click", "scroll"):
        return position_args(method, args)
    if len(args) != 2 or args[0] is not None or not isinstance(args[1], str):
        return False
    value = args[1]
    if method == "pressKey":
        return value in ("ControlOrMeta+a", "Escape", "BackSpace", "Delete", "ArrowDown", "ArrowUp")
    return safe_text(method, value)


def extension_action(code):
    """One tab, one action, and the same tab's screenshot, plus limited lifecycle calls."""
    if code in SETUP or WORKER.fullmatch(code) or NEW.fullmatch(code) or LIFECYCLE.fullmatch(code):
        return True
    shot = re.fullmatch(SHOT, code)
    if shot:
        return bool(re.fullmatch(TAB, shot[1]))
    match = ACTION.fullmatch(code)
    if match:
        return match[1] == match[4] and tab_args(match[2], json.loads("[" + match[3] + "]"))
    match = RESUME.fullmatch(code) or CHOOSE.fullmatch(code) or HANDOFF.fullmatch(code)
    if match:
        return match[1] == match.groups()[-1]
    match = ATTACH.fullmatch(code)
    if match:
        return match[1] == match[3] and staged(json.loads(match[2]), match[1][1:])
    return False
