"""Read-only copies of the files a job in progress may attach to an employer's form.

Claude Code is denied reading ApplyDesk's data folder, and Chrome uploads only files the agent's session may read,
so a stored original is never handed to the agent. When a job begins, ApplyDesk copies exactly the files that job
may attach into the job's own folder here and returns those paths; the copies are removed when the job ends.
"""

import contextlib
import copy
import hashlib
import os
import shutil
import unicodedata
from pathlib import Path

# What one macOS file name holds, and the longest tail after a dot that is still read as an extension.
NAME_BYTES, EXTENSION_BYTES = 255, 32
UNSAFE = {0: None, ord("/"): "-", ord("\\"): "-"}  # NUL cannot be in a name; a separator would add a folder.


def staging_root(data_root):
    """Where one data folder's job files are staged: beside the data, or in the user's Caches for the installed app."""
    data, home = Path(data_root).resolve(), Path.home()
    # The upload hook compares resolved paths as text, so the base is resolved and only plain names are added to it.
    if data.is_relative_to((home / "Library/Application Support").resolve()):
        # Claude Code may read nothing under Application Support/ApplyDesk*, so these copies cannot live there.
        digest = hashlib.sha256(str(data).encode()).hexdigest()[:8]
        return (home / "Library/Caches").resolve() / "ApplyDesk/uploads" / f"{data.name}-{digest}"
    return data / "uploads"


def upload_name(filename):
    """Make a file's display name safe as one path component; only its staged copy is ever named with it."""
    # One spelling of each accented letter: the upload hook compares the path as text, and a name from a synced
    # folder can spell "é" as two characters where an agent that copies the path writes one.
    name = unicodedata.normalize("NFC", filename.encode(errors="ignore").decode()).translate(UNSAFE)
    stem, dot, extension = name.rpartition(".")
    if not dot or len(extension.encode()) > EXTENSION_BYTES:
        stem, extension = name, ""
    stem = stem.lstrip(".")  # A leading dot would hide the file.
    if not stem.strip():
        stem = "Document"
    suffix = "." + extension if extension else ""
    return stem.encode()[:NAME_BYTES - len(suffix.encode())].decode(errors="ignore") + suffix


class UploadStaging:
    """One read-only copy of each file a job in progress may attach, at <root>/<job id>/<document id>/<file name>."""

    def __init__(self, data_root):
        self.root = staging_root(data_root)

    def for_job(self, job_id):
        """One job's own folder: jobs in progress together never share a copy, and ending one leaves the others' files."""
        folder = self.root / job_id
        if folder.parent != self.root or job_id.startswith("."):
            raise ValueError("Job not found.")
        part = copy.copy(self)
        part.root = folder
        return part

    def prune(self):
        """Remove the folder itself once no job has files in it; with any left, it stays."""
        with contextlib.suppress(OSError):
            self.root.rmdir()

    def clear(self):
        """Remove every staged copy; an empty or missing folder is fine."""
        if self.root.is_symlink():
            self.root.unlink(missing_ok=True)  # A link left in the folder's place is removed, never followed.
        if self.root.parent.resolve() != self.root.parent:
            return  # A link above the folder: nothing was ever staged through it, so nothing behind it is ApplyDesk's to remove.
        shutil.rmtree(self.root, ignore_errors=True)

    def stage(self, document_id, filename, data):
        """Write a new read-only copy of one file and return its absolute path, the only path the agent is given."""
        folder = self.root / document_id
        if folder.parent != self.root or document_id.startswith("."):
            raise ValueError("Document not found.")
        if folder.resolve() != folder:
            raise RuntimeError("ApplyDesk's upload folder is a link, so no file was copied into it.")
        shutil.rmtree(folder, ignore_errors=True)  # A document staged again gets a new copy, never an old one.
        for level in reversed([folder, *folder.parents]):
            if not level.is_dir():
                level.mkdir(mode=0o700)
        # Finder treats colons as separators, and some employers reject them in upload names.
        path = folder / upload_name(filename).replace(":", "-")
        # Always a new file with its own bytes: Chrome refuses to upload a file that has several hard links.
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400), "wb") as copy:
            copy.write(data)
        return str(path)
