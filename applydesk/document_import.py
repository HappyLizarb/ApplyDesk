"""Validate, read, and preview uploaded PDF and DOCX files."""

import os
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree
import pdfplumber

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
W = "{" + NS["w"] + "}"
MAX_UPLOAD = 20 * 1024 * 1024
MAX_PAGES = 40
RUNTIME = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies"
SOFFICE = os.environ.get("APPLYDESK_SOFFICE") or shutil.which("soffice") or RUNTIME / "bin/override/soffice"
PDFTOPPM = os.environ.get("APPLYDESK_PDFTOPPM") or shutil.which("pdftoppm") or RUNTIME / "bin/override/pdftoppm"
# Reading a document never needs the internet, so a booby-trapped file cannot contact anyone while it is rendered.
SANDBOX = "/usr/bin/sandbox-exec"
NO_NETWORK = "(version 1)(allow default)(deny network-outbound (remote ip))(deny network-inbound (local ip))"
PART = re.compile(r"word/(document|header\d+|footer\d+|footnotes|endnotes)\.xml$")
# A resume that can no longer be read as it was saved has one remedy: uploading it again in its place.
REPLACE_IN_PROFILE = "Use Replace in Profile to upload it again."
RESUME_CHANGED = "The selected resume changed. " + REPLACE_IN_PROFILE


def validate_upload(filename, data):
    # Never use an uploaded path as a filesystem destination.
    if not isinstance(filename, str) or Path(filename).name != filename or "\\" in filename:
        raise ValueError("Choose a filename without directory components.")
    extension = Path(filename).suffix.lower()
    if extension not in {".pdf", ".docx"} or not data or len(data) > MAX_UPLOAD:
        raise ValueError("Upload a nonempty PDF or DOCX no larger than 20 MB.")
    if extension == ".pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("The file does not contain a PDF.")
    if extension == ".docx":
        validate_package(data)
    return extension


def validate_package(data):
    # Reject active or externally loaded content before LibreOffice sees the file.
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 3000 or sum(item.file_size for item in entries) > 100 * 1024 * 1024:
                raise ValueError("The DOCX package is too large to process safely.")
            names = {entry.filename for entry in entries}
            if len(names) != len(entries):
                raise ValueError("The DOCX package contains ambiguous duplicate entries.")
            if "word/document.xml" not in names:
                raise ValueError("The file does not contain a DOCX document.")
            for entry in entries:
                if any(part in entry.filename.lower() for part in ("vbaproject", "embeddings/", "activex/")):
                    raise ValueError("Remove macros and embedded active objects before importing.")
                if entry.filename.endswith(".rels"):
                    relationships = parse_xml(archive.read(entry.filename))
                    for relationship in relationships:
                        if relationship.get("TargetMode") == "External" and not relationship.get("Type", "").endswith("/hyperlink"):
                            raise ValueError("Externally linked document content is not supported.")
    except BadZipFile as error:
        raise ValueError("The DOCX package is invalid.") from error


def parse_xml(data):
    # Disable entity resolution even though normal OOXML does not need entities.
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    return etree.fromstring(data, parser)


def _paragraph_text(paragraph):
    """Preserve tabs and line breaks while leaving nested text boxes for their own paragraphs."""
    parts = []
    for node in paragraph.iter(W + "t", W + "tab", W + "br"):
        if next(node.iterancestors(W + "p"), None) is paragraph:
            parts.append("\t" if node.tag == W + "tab" else "\n" if node.tag == W + "br" else node.text or "")
    return "".join(parts) if parts else None


def docx_paragraphs(path):
    """The text of each paragraph in the body, headers, footers and notes, in document order."""
    paragraphs = []
    with ZipFile(path) as archive:
        for name in sorted(filter(PART.fullmatch, archive.namelist())):
            for paragraph in parse_xml(archive.read(name)).iter(W + "p"):
                text = _paragraph_text(paragraph)
                if text is not None:
                    paragraphs.append(text)
    return paragraphs


def read_docx(path):
    """A DOCX file's readable text, one paragraph after another."""
    return "\n".join(docx_paragraphs(path))


def read_pdf(path, *, with_page_count=False):
    """Read the text layer and, when rendering the same file, reuse its page count."""
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        if page_count > MAX_PAGES:
            raise ValueError(f"Documents may contain at most {MAX_PAGES} pages.")
        text = "\n\n".join("\n".join(line["text"] for line in page.extract_text_lines(return_chars=False))
                           for page in pdf.pages)
        return (text, page_count) if with_page_count else text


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


def render_docx(source, directory):
    # Separate office profiles avoid profile locks when two documents render together.
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory, prefix=".office-") as profile:
        run_renderer([SOFFICE, f"-env:UserInstallation={Path(profile).as_uri()}",
                      "--headless", "--convert-to", "pdf", "--outdir", directory, source])
    result = directory / (source.stem + ".pdf")
    if not result.is_file() or not result.stat().st_size:
        raise RuntimeError("LibreOffice did not produce a PDF preview.")
    return result, render_pdf(result, directory)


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
