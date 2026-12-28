"""Store uploaded originals, render previews, and verify saved documents."""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading
import uuid

from .document_import import MAX_PAGES, RESUME_CHANGED, read_pdf, render_pdf, validate_upload
from .document_deletion import recover_deletions, remove_unused


def is_pdf_upload(record):
    """Generated letters use their saved PDF. Personal files must be PDF originals."""
    path = "pdf_path" if record["kind"] == "document" else "source_path"
    return (Path(record.get(path) or "").suffix.lower() == ".pdf"
            and Path(record.get("filename") or "").suffix.lower() == ".pdf")


class DocumentService:
    def __init__(self, root: Path):
        # A private directory contains originals, previews, and immutable versions.
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        self.manifest_path = self.root / "manifest.json"
        self.lock = threading.RLock()
        self.manifest = json.loads(self.manifest_path.read_text()) if self.manifest_path.exists() else {}
        recover_deletions(self.root, self.manifest)

    def _save(self, record):
        # Atomic replacement prevents a partial manifest after an interrupted save.
        with self.lock:
            self._write_manifest({**self.manifest, record["id"]: record})
        return deepcopy(record)

    def _write_manifest(self, records):
        """Publish metadata only after its atomic disk replacement succeeds."""
        temporary = self.root / "manifest.tmp"
        temporary.write_text(json.dumps(records, indent=2), encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(self.manifest_path)
        self.manifest = records

    def import_file(self, filename: str, data: bytes, kind: str) -> dict:
        """Keep the original PDF as the single source for downloads and staging."""
        record = {"kind": kind, "filename": filename}
        if kind == "resume":
            record.update(document_type="resume", title=filename)
        return self._store("original.pdf", data, record)

    def save_letter(self, job_id: str, filename: str, pdf: bytes, letter_text: str) -> dict:
        """Keep the agent's words separately from the rendered PDF, which includes the letterhead."""
        record = {"kind": "document", "document_type": "cover_letter", "job_id": job_id, "filename": filename,
                  "title": filename.removesuffix(".pdf"), "letter_text": letter_text}
        return self._store("letter.pdf", pdf, record)

    def _store(self, source_name, data, record):
        """Publish the PDF and its page images together or remove the whole unfinished directory."""
        validate_upload(record["filename"], data)
        identity = uuid.uuid4().hex
        directory = self.root / identity
        directory.mkdir(mode=0o700)
        pdf = directory / source_name
        try:
            pdf.write_bytes(data)
            text, page_count = read_pdf(pdf)
            images = render_pdf(pdf, directory / "source-preview", page_count=page_count)
            digest = hashlib.sha256(data).hexdigest()
            record.update(id=identity, created_at=datetime.now(timezone.utc).isoformat(), text=text,
                          pdf_path=str(pdf.relative_to(self.root)), image_paths=[str(path.relative_to(self.root)) for path in images])
            if record["kind"] != "document":
                record.update(source_path=record["pdf_path"], source_sha256=digest)
            if record["kind"] in {"resume", "document"}:
                record["sha256"] = digest
            record["warnings"] = ([] if text.strip() else
                                  ["No extractable text was found. OCR is not included; enter profile facts manually."])
            for path in directory.rglob("*"):
                path.chmod(0o700 if path.is_dir() else 0o600)
            return self._save(record)
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    def verify(self, document_id):
        """Check a library version without handing the caller its private contents."""
        self.verified_upload(self.get(document_id))
        return True

    def verified_upload(self, record):
        """Verify a saved record and return the exact bytes to stage, without reopening a checked file."""
        if record["kind"] == "resume":
            source = self._original(record)
            if record["pdf_path"] != record["source_path"] or record["source_sha256"] != record["sha256"]:
                raise ValueError(RESUME_CHANGED)
            return source
        if record["kind"] != "document" or not is_pdf_upload(record):
            raise ValueError("Choose a generated PDF document.")
        pdf = self.asset(record["pdf_path"]).read_bytes()
        if hashlib.sha256(pdf).hexdigest() != record["sha256"]:
            raise ValueError("The saved document changed on disk. Restore the original file before using this attachment.")
        return pdf

    def get(self, identity):
        # IDs resolve only through the manifest, not arbitrary user-supplied paths.
        with self.lock:
            if identity not in self.manifest:
                raise ValueError("Document not found.")
            return deepcopy(self.manifest[identity])

    def preview(self, identity):
        """Read the saved version's page images or rebuild missing pages from its own PDF."""
        with self.lock:
            record = self.get(identity)
            paths = record.get("image_paths") or []
            if 0 < len(paths) <= MAX_PAGES and all((self.root / path).is_file() for path in paths):
                return record
            directory = (self.root / identity).resolve()
            if directory.parent != self.root or not directory.is_dir():
                return {**record, "image_paths": []}
            rendered = None
            try:
                _, pdf = self.asset_bytes(record["pdf_path"])
                expected = record.get("sha256")
                if expected and hashlib.sha256(pdf).hexdigest() != expected:
                    return {**record, "image_paths": []}
                rendered = Path(tempfile.mkdtemp(prefix="pages-", dir=directory))
                pages = [str(path.relative_to(self.root)) for path in render_pdf(pdf, rendered)]
                return self._save({**record, "image_paths": pages})
            except Exception:
                if rendered:
                    shutil.rmtree(rendered, ignore_errors=True)
                return {**record, "image_paths": []}

    def remove_upload(self, identity):
        """Delete any selected document's original, previews and manifest entry."""
        with self.lock:
            self.get(identity)
            return remove_unused(self, identity)

    def list_documents(self):
        # All versions are retained so applications can name the exact uploaded file.
        with self.lock:
            return deepcopy([record for record in self.manifest.values() if record["kind"] in {"document", "resume"}])

    def original_bytes(self, identity):
        """Return a saved file exactly as it was imported; bytes that no longer match are refused, never used."""
        return self._original(self.get(identity))

    def _original(self, record):
        """Reject an original that no longer matches the hash saved at import."""
        if not is_pdf_upload(record):
            raise ValueError("Replace this file with a PDF in Profile before using it for applications.")
        data = self.asset(record["source_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != record["source_sha256"]:
            raise ValueError(RESUME_CHANGED if record["kind"] == "resume" else
                             "The saved file changed on disk and can no longer be used.")
        return data

    def asset_bytes(self, path):
        """Serve one stored file of a private document, by a path its record names."""
        relative = Path(path)
        if len(relative.parts) < 2 or relative.is_absolute():
            raise ValueError("Document asset not found.")
        record = self.get(relative.parts[0])
        allowed = (record.get("source_path"), record.get("pdf_path"), *record.get("image_paths", []))
        if path not in allowed:
            raise ValueError("Document asset not found.")
        asset = self.asset(path)
        return asset.name, asset.read_bytes()

    def asset(self, path):
        """Resolve one stored media file of a document; nothing outside the documents folder is ever exposed."""
        relative = Path(path)
        candidate = (self.root / relative).resolve()
        if (relative.is_absolute() or not candidate.is_relative_to(self.root) or candidate.suffix.lower() not in {".pdf", ".png"}
                or any(part.startswith(".") for part in relative.parts) or not candidate.is_file()):
            raise ValueError("Document asset not found.")
        return candidate
