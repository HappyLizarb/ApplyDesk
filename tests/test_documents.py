"""Document provenance and real rendering checks, using temporary private files."""

import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from docx import Document
from docx.shared import Inches, Pt
from reportlab.pdfgen import canvas

from applydesk.document_import import validate_upload
from applydesk.documents import DocumentService


def sample_docx():
    # This synthetic fixture includes table and header text missed by simple readers.
    document = Document()
    section = document.sections[0]
    section.top_margin = section.bottom_margin = Inches(0.65)
    document.styles["Normal"].font.name = "Arial"
    document.styles["Normal"].font.size = Pt(10)
    section.header.paragraphs[0].text = "SAMPLE PROFILE"
    document.add_heading("Alex Sample", 0)
    document.add_paragraph("alex@example.test | San Francisco")
    document.add_heading("Experience", 1)
    paragraph = document.add_paragraph("Software intern\t2025")
    paragraph.add_run("\nBuilt a tested scheduling tool.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Education"
    table.cell(0, 1).text = "Example University"
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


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


def saved_letter(service, job_id):
    """Save a cover letter's record and files as write_cover_letter leaves them, without running a renderer."""
    docx, pdf, identity = sample_docx(), sample_pdf(), "saved-letter"
    directory = service.root / identity
    directory.mkdir()
    (directory / "letter.docx").write_bytes(docx)
    (directory / "preview.pdf").write_bytes(pdf)
    (directory / "page.png").write_bytes(b"synthetic preview")
    return service._save({"id": identity, "kind": "document", "document_type": "cover_letter", "job_id": job_id,
                          "filename": "Letter.pdf", "title": "Saved letter", "docx_path": f"{identity}/letter.docx",
                          "pdf_path": f"{identity}/preview.pdf", "image_paths": [f"{identity}/page.png"],
                          "text": "Saved letter text",
                          "sha256": hashlib.sha256(pdf).hexdigest(), "docx_sha256": hashlib.sha256(docx).hexdigest()})


class DocumentTests(unittest.TestCase):
    def setUp(self):
        # Each service has a private root and no real user documents.
        self.temporary = tempfile.TemporaryDirectory(prefix="applydesk-doc-test-")
        self.service = DocumentService(Path(self.temporary.name))

    def tearDown(self):
        # Do not retain synthetic identity information in the application workspace.
        self.temporary.cleanup()

    def test_filename_and_package_validation(self):
        # Upload validation happens before any renderer touches untrusted files.
        for filename, data in (("../resume.pdf", b"%PDF-test"), ("fake.docx", b"wrong"),
                               ("resume.txt", b"text"), ("empty.pdf", b"")):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                validate_upload(filename, data)

    def test_profile_docx_preserves_original_header_and_table_with_rendered_preview(self):
        """Profile extraction retains content in the header and table, plus every original byte."""
        data = sample_docx()
        record = self.service.import_file("profile.docx", data, "profile")
        self.assertEqual(self.service.asset(record["source_path"]).read_bytes(), data)
        self.assertIn("Education", record["text"])
        self.assertIn("SAMPLE PROFILE", record["text"])
        self.assertEqual(len(record["image_paths"]), 1)
        self.assertTrue(self.service.asset(record["image_paths"][0]).read_bytes().startswith(b"\x89PNG"))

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
        for filename, data in (("Resume.pdf", pdf), ("Resume.docx", sample_docx())):
            with self.subTest(filename=filename):
                record = self.service.import_file(filename, data, "resume")
                self.assertLessEqual(set(transcript), set(record))
                self.assertEqual((record["document_type"], record["title"]), ("resume", filename))
                self.assertEqual(record["source_path"], record["id"] + "/original" + Path(filename).suffix)
                previewed = self.service.asset(record["pdf_path"]).read_bytes()
                self.assertEqual(record["sha256"], hashlib.sha256(previewed).hexdigest())
                self.assertTrue(self.service.verify(record["id"]))
                self.assertEqual(self.service.original_bytes(record["id"]), data)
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
        self.assertEqual(reopened.list_documents(), [letter])
        self.assertEqual(reopened.get(letter["id"])["job_id"], "example-job")
        self.assertTrue(reopened.verify(letter["id"]))
        reopened.asset(letter["pdf_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            reopened.verify(letter["id"])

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
