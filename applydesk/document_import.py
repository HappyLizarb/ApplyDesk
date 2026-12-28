"""Validate, read, and preview PDF documents."""

import os
import shutil
import subprocess
from io import BytesIO
from pathlib import Path

import pdfplumber

MAX_UPLOAD = 20 * 1024 * 1024
MAX_PAGES = 40
RUNTIME = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies"
PDFTOPPM = os.environ.get("APPLYDESK_PDFTOPPM") or shutil.which("pdftoppm") or RUNTIME / "bin/override/pdftoppm"
# Reading a document never needs the internet, so a booby-trapped file cannot contact anyone while it is rendered.
SANDBOX = "/usr/bin/sandbox-exec"
NO_NETWORK = "(version 1)(allow default)(deny network-outbound (remote ip))(deny network-inbound (local ip))"
# A resume that can no longer be read as it was saved has one remedy: uploading it again in its place.
REPLACE_IN_PROFILE = "Use Replace in Profile to upload it again."
RESUME_CHANGED = "The selected resume changed. " + REPLACE_IN_PROFILE


def validate_upload(filename, data):
    # Never use an uploaded path as a filesystem destination.
    if not isinstance(filename, str) or Path(filename).name != filename or "\\" in filename:
        raise ValueError("Choose a filename without directory components.")
    if Path(filename).suffix.lower() != ".pdf" or not data or len(data) > MAX_UPLOAD:
        raise ValueError("Upload a nonempty PDF no larger than 20 MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("The file does not contain a PDF.")


def read_pdf(path):
    """Read the text layer and page count together for preview rendering."""
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        if page_count > MAX_PAGES:
            raise ValueError(f"Documents may contain at most {MAX_PAGES} pages.")
        text = "\n\n".join("\n".join(line["text"] for line in page.extract_text_lines(return_chars=False))
                           for page in pdf.pages)
        return text, page_count


def run_renderer(command, input_bytes=None):
    # Never interpolate document names into a shell command.
    offline = [SANDBOX, "-p", NO_NETWORK] if os.path.exists(SANDBOX) else []
    try:
        result = subprocess.run(offline + [str(item) for item in command], capture_output=True,
                                input=input_bytes, timeout=90, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Document renderer is unavailable: {error}") from error
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors="replace").strip()[-1200:]
        raise RuntimeError(f"Document rendering failed: {detail}")


def render_pdf(source, directory, *, page_count=None):
    # Bound preview expansion; a valid PDF must render every page for later review.
    data = source if isinstance(source, bytes) else None
    if page_count is None:
        with pdfplumber.open(BytesIO(data) if data is not None else source) as pdf:
            page_count = len(pdf.pages)
    if not 1 <= page_count <= MAX_PAGES:
        raise ValueError(f"PDF previews require between 1 and {MAX_PAGES} pages.")
    directory.mkdir(parents=True, exist_ok=True)
    run_renderer([PDFTOPPM, "-scale-to", "1800", "-png", "-" if data is not None else source, directory / "page"], data)
    images = sorted(directory.glob("page-*.png"), key=lambda path: int(path.stem.split("-")[-1]))
    if len(images) != page_count:
        raise RuntimeError("Some PDF preview pages did not render.")
    return images
