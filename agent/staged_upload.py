"""Checks the agent guards share: what typed text stands for, and whether ApplyDesk staged a file for an active application."""

import contextlib
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

DEFAULT_DATA_DIR = Path.home() / "Library/Application Support/ApplyDesk"
# Claude's upload call omits a job ID. An explicit missing or empty Codex ID must still fail.
_ANY_JOB = object()
INTERNAL_SCHEMES = ("javascript:", "view-source:", "devtools:", "chrome:", "chrome-extension:", "about:", "data:", "file:")


def internal_address(value):
    """Whether the address bar would run this text as a script or open a browser-internal or local page."""
    # Without the spaces, line breaks and control characters that an address may contain or begin with.
    compact = "".join(character for character in value.lower() if character > " " and not character.isspace())
    return compact.startswith(INTERNAL_SCHEMES)


def local_path(value):
    """Whether the native file picker, or the address bar, would take this text for a file or folder of this Mac."""
    text = value.strip("".join(map(chr, range(33)))).strip()
    return bool(text.startswith("/") or re.match(r"~([a-z_][^/\s]*)?(/|$)", text, re.IGNORECASE) or ".." in text.split("/"))


def _listed_hash(path, job_id):
    """Look up a path only in the requested active job, or across active jobs for Claude."""
    root = Path(os.environ.get("APPLYDESK_DATA_DIR") or DEFAULT_DATA_DIR).resolve()
    uri = (root / "workspace.sqlite").as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("SELECT data FROM records WHERE kind='application_run' AND json_extract(data,'$.status')='running'")
        for row in rows:
            jobs = json.loads(row[0]).get("in_progress") or {}
            for active_id, entry in jobs.items():
                if job_id is not _ANY_JOB and job_id != active_id:
                    continue
                digest = (entry.get("upload_hashes") or {}).get(path)
                if digest:
                    return digest
    return None


def staged(path, job_id=_ANY_JOB):
    """Accept only the original resolved path and unchanged bytes while the job is in progress."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return False
    if job_id is not _ANY_JOB and (not isinstance(job_id, str) or not job_id):
        return False
    try:
        digest = _listed_hash(path, job_id)
        if not digest:
            return False
        source = Path(path)
        if str(source.resolve(strict=True)) != path or not source.is_file():
            return False
        return hashlib.sha256(source.read_bytes()).hexdigest() == digest
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
        return False
