"""Local job-application hub: profile, documents, tracker and the agent's rules and safeguards."""

from pathlib import Path

# The wheel keeps the launcher and web assets together, just as the desktop bundle does.
PROGRAM_ROOT = Path(__file__).resolve().parent.parent / "applydesk_desktop"
if not (PROGRAM_ROOT / "run.py").is_file():
    PROGRAM_ROOT = PROGRAM_ROOT.parent
