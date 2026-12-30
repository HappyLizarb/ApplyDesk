"""Document provenance and real rendering checks, using temporary private files."""

import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from reportlab.pdfgen import canvas

from applydesk.document_import import MAX_UPLOAD, validate_upload
from applydesk.documents import DocumentService


def sample_pdf():
    # Generate real PDF bytes for extraction, integrity, and preview checks.
    stream = BytesIO()
    page = canvas.Canvas(stream)
    page.setFont("Helvetica-Bold", 20)
    page.drawString(48, 780, "Alex Sample")
    page.setFont("Helvetica", 11)
    page.drawString(48, 750, "Software engineering student")
    page.drawString(48, 725, "Built a scheduling tool with Python")
    page.save()
    return stream.getvalue()


def legacy_upload(service, identity):
    """Simulate an old non-PDF upload alongside its existing cached PDF preview."""
    record = service.get(identity)
    source = f"{identity}/original.docx"
    data = b"legacy source"
    (service.root / source).write_bytes(data)
    return service._save({**record, "source_path": source, "filename": "Original.docx",
                          "source_sha256": hashlib.sha256(data).hexdigest()})


def saved_letter(service, job_id):
    """The saved PDF from an earlier release must work even without the old editable source."""
    pdf, identity = sample_pdf(), "saved-letter"
    directory = service.root / identity
    directory.mkdir()
    (directory / "preview.pdf").write_bytes(pdf)
    (directory / "page.png").write_bytes(b"synthetic preview")
    return service._save({"id": identity, "kind": "document", "document_type": "cover_letter", "job_id": job_id,
                          "filename": "Letter.pdf", "title": "Saved letter", "docx_path": f"{identity}/letter.docx",
                          "pdf_path": f"{identity}/preview.pdf", "image_paths": [f"{identity}/page.png"],
                          "text": "Saved letter text", "letter_text": "Saved letter text",
                          "sha256": hashlib.sha256(pdf).hexdigest(), "docx_sha256": hashlib.sha256(b"old").hexdigest()})


class DocumentTests(unittest.TestCase):
    def setUp(self):
        # Each service has a private root and no real user documents.
        self.temporary = tempfile.TemporaryDirectory(prefix="applydesk-doc-test-")
        self.service = DocumentService(Path(self.temporary.name))

    def tearDown(self):
        # Do not retain synthetic identity information in the application workspace.
        self.temporary.cleanup()

    def test_filename_and_size_validation(self):
        """Upload validation precedes any attempt to render untrusted files."""
        for filename, data in (("../resume.pdf", b"%PDF-test"), ("resume.txt", b"text"), ("empty.pdf", b""),
                               ("long.pdf", b"%PDF-" + bytes(MAX_UPLOAD))):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                validate_upload(filename, data)

    def test_only_pdf_uploads_are_accepted(self):
        """Reject both an unsupported extension and a renamed non-PDF before publishing anything."""
        for kind in ("resume", "transcript", "profile"):
            for filename, data in (("wrong.docx", sample_pdf()), ("renamed.pdf", b"PK\x03\x04")):
                with self.subTest(kind=kind, filename=filename), self.assertRaises(ValueError):
                    self.service.import_file(filename, data, kind)
        self.assertEqual(self.service.manifest, {})
        self.assertEqual(list(self.service.root.iterdir()), [])

    def test_transcript_pdf_remains_the_original_after_text_extraction(self):
        """Transcript import keeps the same PDF for download and records a readable preview."""
        data = sample_pdf()
        record = self.service.import_file("transcript.pdf", data, "transcript")
        self.assertEqual(self.service.asset(record["source_path"]).read_bytes(), data)
        self.assertEqual(record["pdf_path"], record["source_path"])
        self.assertIn("Built a scheduling tool with Python", record["text"])
        self.assertEqual(record["warnings"], [])
        self.assertTrue(self.service.asset(record["image_paths"][0]).is_file())

    def test_resume_import_leaves_a_complete_record_whose_original_and_preview_verify(self):
        """A resume gets all that an import gives a transcript, plus a title and its previewed PDF's hash."""
        pdf = sample_pdf()
        transcript = self.service.import_file("Resume.pdf", pdf, "transcript")
        for filename in ("Resume.pdf", "Resume.PDF"):
            with self.subTest(filename=filename):
                record = self.service.import_file(filename, pdf, "resume")
                self.assertLessEqual(set(transcript), set(record))
                self.assertEqual((record["document_type"], record["title"]), ("resume", filename))
                self.assertEqual(record["source_path"], record["id"] + "/original.pdf")
                previewed = self.service.asset(record["pdf_path"]).read_bytes()
                self.assertEqual(record["sha256"], hashlib.sha256(previewed).hexdigest())
                self.assertTrue(self.service.verified_upload(self.service.get(record["id"])))
                self.assertEqual(self.service.original_bytes(record["id"]), pdf)
        self.assertEqual(self.service.original_bytes(transcript["id"]), pdf)

    def test_original_bytes_are_refused_once_the_stored_file_changed(self):
        """Staging and verification share one reader, so changed bytes can never be attached."""
        record = self.service.import_file("transcript.pdf", sample_pdf(), "transcript")
        self.service.asset(record["source_path"]).write_bytes(b"%PDF-1.7 changed")
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            self.service.original_bytes(record["id"])
        with self.assertRaisesRegex(ValueError, "not found"):
            self.service.original_bytes("missing")

    def test_saved_files_are_readable_and_hashes_detect_tampering_after_restart(self):
        letter = saved_letter(self.service, "example-job")
        reopened = DocumentService(self.service.root)
        self.assertEqual(reopened.manifest, {letter["id"]: letter})
        self.assertEqual(reopened.get(letter["id"])["job_id"], "example-job")
        self.assertTrue(reopened.verified_upload(reopened.get(letter["id"])))
        self.assertEqual(reopened.verified_upload(letter), reopened.asset(letter["pdf_path"]).read_bytes())
        reopened.asset(letter["pdf_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            reopened.verified_upload(reopened.get(letter["id"]))

    def test_a_missing_preview_page_is_rebuilt_from_the_saved_pdf_without_changing_it(self):
        """Recover a missing page image from the exact saved version, keeping downloads intact."""
        letter = saved_letter(self.service, "example-job")
        self.service.asset(letter["image_paths"][0]).unlink()
        pdf = self.service.asset(letter["pdf_path"])
        original = pdf.read_bytes()
        preview = self.service.preview(letter["id"])
        page = self.service.asset(preview["image_paths"][0])
        self.assertEqual(page.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(pdf.read_bytes(), original)
        self.assertEqual(DocumentService(self.service.root).preview(letter["id"]), preview)
        # A page cannot be rebuilt from a PDF that no longer is the saved one.
        page.unlink()
        pdf.write_bytes(b"changed")
        self.assertEqual(self.service.preview(letter["id"])["image_paths"], [])

    def test_paths_outside_the_document_root_are_rejected(self):
        with self.assertRaises(ValueError):
            self.service.asset("../../../../etc/passwd")
