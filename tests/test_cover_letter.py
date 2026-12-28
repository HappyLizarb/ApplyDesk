"""Cover letters: the DOCX ApplyDesk lays out, and the agent's write_cover_letter call from its text to the staged PDF."""

import hashlib
import json
import os
from datetime import date
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree
import pdfplumber
from PIL import Image

from applydesk.cover_letter import MAX_LENGTH, applicant_name, letter_docx, letter_name, letter_paragraphs, letter_text
from applydesk.document_deletion import DocumentDeletion
from applydesk.document_import import NS, docx_paragraphs, validate_package
from applydesk.documents import DocumentService
from applydesk.hub_runs import HubRuns, JOB_IN_PROGRESS
from applydesk.submission_ledger import attempt_key
from agent_server_helpers import AgentServerFixture
from hub_fixture import DESCRIPTION, LETTER, HubFixture
from test_documents import sample_pdf
from workspace_fixture import stored_document

IDENTITY = {"legal_name": "Alex Test", "family_name": "", "email": "alex@example.test", "phone_country_code": "+1",
            "phone": "415 555 0101", "city": "San Jose", "region": "CA"}
CONTACT = "alex@example.test | +1 415 555 0101 | San Jose, CA"
UPLOAD_HOOK = Path(__file__).resolve().parent.parent / "agent/.claude/hooks/browser_guard.py"
BODY = ["Dear Hiring Team,", "I am applying for the Hardware Engineer role. I test electronic hardware and write Python test scripts.",
        "Sincerely,\nAlex Test"]


def today():
    """Today's date as a letter writes it out."""
    return f"{date.today():%B} {date.today().day}, {date.today().year}"


def texts(docx):
    """Each paragraph of a letter as a reader shows it, with a line break inside a paragraph as a new line."""
    return docx_paragraphs(BytesIO(docx))


def body(docx):
    """The letter's one document part, parsed."""
    with ZipFile(BytesIO(docx)) as archive:
        return etree.fromstring(archive.read("word/document.xml"))


def quick_render(source, directory):
    """Stand in for LibreOffice where a test is not about the pages: a small real PDF and one page image."""
    directory.mkdir(parents=True, exist_ok=True)
    pdf, page = directory / (source.stem + ".pdf"), directory / "page-1.png"
    pdf.write_bytes(sample_pdf())
    Image.new("RGB", (4, 4), "white").save(page)
    return pdf, [page]


class LetterDocumentTests(unittest.TestCase):
    def test_the_letter_has_a_letterhead_todays_date_and_the_text_in_plain_business_format(self):
        docx = letter_docx(IDENTITY, LETTER)
        validate_package(docx)
        self.assertEqual(texts(docx), ["Alex Test", CONTACT, today(), *BODY])
        document = body(docx)
        bold = [bool(run.xpath("w:rPr/w:b", namespaces=NS)) for run in document.xpath("//w:r", namespaces=NS)]
        self.assertEqual(bold, [True] + [False] * 5)  # Only the applicant's name stands out.
        fonts = {(font.get(f"{{{NS['w']}}}ascii"), font.get(f"{{{NS['w']}}}hAnsi")) for font in document.xpath("//w:rFonts", namespaces=NS)}
        sizes = document.xpath("//w:rPr/w:sz/@w:val", namespaces=NS)
        self.assertEqual((fonts, sizes), ({("Arial", "Arial")}, ["22"] * 6))  # 11 pt, written in half-points.
        margins = document.xpath("//w:sectPr/w:pgMar", namespaces=NS)[0]
        self.assertEqual([margins.get(f"{{{NS['w']}}}{side}") for side in ("top", "right", "bottom", "left")], ["1440"] * 4)
        with ZipFile(BytesIO(docx)) as archive:
            self.assertEqual(archive.namelist(), ["[Content_Types].xml", "_rels/.rels", "word/document.xml"])

    def test_blank_profile_fields_are_left_out_of_the_letterhead(self):
        for changes, contact in (({"phone": ""}, "alex@example.test | San Jose, CA"),  # A calling code alone is no phone number.
                                 ({"phone_country_code": "", "city": ""}, "alex@example.test | 415 555 0101 | CA"),
                                 ({"email": "", "region": ""}, "+1 415 555 0101 | San Jose"),
                                 ({"email": " ", "phone": "", "city": "", "region": ""}, None)):
            with self.subTest(changes=changes):
                expected = ["Alex Test", *([contact] if contact else []), today(), *BODY]
                self.assertEqual(texts(letter_docx({**IDENTITY, **changes}, LETTER)), expected)
        nameless = {**IDENTITY, "legal_name": ""}
        self.assertEqual(texts(letter_docx(nameless, LETTER)), [CONTACT, today(), *BODY])
        self.assertEqual(texts(letter_docx(dict.fromkeys(IDENTITY, ""), LETTER)), [today(), *BODY])

    def test_the_name_is_the_legal_name_with_the_family_name_added_only_when_it_is_missing(self):
        for legal, family, name in (("Alex Test", "", "Alex Test"), ("Alex", "Test", "Alex Test"), ("Alex Test", "test", "Alex Test"),
                                    ("Test Alex", "Test", "Test Alex"), ("Alex  Maria\tde la Test", "De La Test", "Alex Maria de la Test"),
                                    ("Alexa Testa", "Test", "Alexa Testa Test"), ("", "Test", "Test"), ("", "", "")):
            with self.subTest(legal=legal, family=family):
                identity = {**IDENTITY, "legal_name": legal, "family_name": family}
                self.assertEqual(applicant_name(identity), name)
                self.assertEqual(letter_name(identity), f"{name} Cover Letter.pdf".strip())
        # The name becomes one safe file name, as every staged file's name does.
        self.assertEqual(letter_name({**IDENTITY, "legal_name": "Alex/Test"}), "Alex-Test Cover Letter.pdf")
        self.assertEqual(letter_name({**IDENTITY, "legal_name": ".Alex"}), "Alex Cover Letter.pdf")

    def test_paragraphs_split_on_blank_lines_and_single_line_breaks_stay(self):
        text = "\n\n  Dear Hiring Team,  \r\n\r\nFirst line\twith   spaces\nsecond line\r\n   \n\t\n\nSincerely,\rAlex Test\n\n"
        paragraphs = [["Dear Hiring Team,"], ["First line with spaces", "second line"], ["Sincerely,", "Alex Test"]]
        self.assertEqual(letter_paragraphs(text), paragraphs)
        tidy = "Dear Hiring Team,\n\nFirst line with spaces\nsecond line\n\nSincerely,\nAlex Test"
        self.assertEqual((letter_text(text), letter_text(tidy)), (tidy, tidy))  # What the agent is handed back.
        docx = letter_docx(IDENTITY, text)
        self.assertEqual(texts(docx)[3:], ["Dear Hiring Team,", "First line with spaces\nsecond line", "Sincerely,\nAlex Test"])
        self.assertEqual(texts(letter_docx(IDENTITY, tidy)), texts(docx))
        two_lines = body(docx).xpath("//w:p", namespaces=NS)[4]
        self.assertEqual([etree.QName(node).localname for node in two_lines.xpath("w:r/*", namespaces=NS)], ["rPr", "t", "br", "t"])

    def test_markup_and_unprintable_characters_stay_plain_text(self):
        hostile = 'I test <w:p>boards</w:p> & write "Python" \'scripts\' ]]> &amp; <!-- x --> \x00\x07\ud83d.'
        shown = 'I test <w:p>boards</w:p> & write "Python" \'scripts\' ]]> &amp; <!-- x --> .'
        identity = {**IDENTITY, "legal_name": 'Alex <b>"Test"</b> & Co\x00', "email": "alex@example.test\x0b"}
        docx = letter_docx(identity, "Dear Hiring Team,\n\n" + hostile)
        validate_package(docx)
        self.assertEqual(texts(docx), ['Alex <b>"Test"</b> & Co', CONTACT, today(), "Dear Hiring Team,", shown])
        document = body(docx)
        self.assertEqual(len(document.xpath("//w:p", namespaces=NS)), 5)  # Nothing in the text became a paragraph of its own.
        self.assertEqual(len(document.xpath("//*[not(self::w:*)]", namespaces=NS)), 0)
        with ZipFile(BytesIO(docx)) as archive:
            raw = archive.read("word/document.xml").decode()
        self.assertIn("&lt;w:p&gt;boards&lt;/w:p&gt; &amp; write", raw)
        self.assertNotIn("<b>", raw)

    def test_a_letter_without_text_or_over_the_limit_is_refused_with_a_sentence(self):
        for text in ("", "  \n\t ", "\x00\x01", None, 5, ["Dear Hiring Team,"]):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Pass the whole cover letter as text"):
                letter_docx(IDENTITY, text)
        with self.assertRaisesRegex(ValueError, "at most 6,000 characters; this one has 6,001"):
            letter_docx(IDENTITY, "x" * (MAX_LENGTH + 1))
        self.assertEqual(texts(letter_docx(IDENTITY, "x" * MAX_LENGTH))[-1], "x" * MAX_LENGTH)


class LetterStorageTests(unittest.TestCase):
    def setUp(self):
        """A private documents folder with nothing saved."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = DocumentService(Path(temp.name))

    def folders(self):
        return [path.name for path in self.service.root.iterdir() if path.is_dir()]

    def test_a_letter_that_cannot_be_rendered_or_is_no_document_leaves_nothing_behind(self):
        with patch("applydesk.documents.render_docx", side_effect=RuntimeError("Document rendering failed.")):
            with self.assertRaisesRegex(RuntimeError, "rendering failed"):
                self.service.save_letter("job", "Alex Test Cover Letter.pdf", letter_docx(IDENTITY, LETTER), LETTER)
        with patch("applydesk.documents.render_docx") as render, self.assertRaisesRegex(ValueError, "DOCX package is invalid"):
            self.service.save_letter("job", "Alex Test Cover Letter.pdf", b"not a package", LETTER)
        render.assert_not_called()  # Nothing reaches the renderer before the package was checked.
        self.assertEqual((self.folders(), self.service.manifest), ([], {}))

    def test_a_saved_letter_is_a_generated_document_that_verifies_until_either_file_changes(self):
        docx = letter_docx(IDENTITY, LETTER)
        with patch("applydesk.documents.render_docx", quick_render):
            record = self.service.save_letter("job", "Alex Test Cover Letter.pdf", docx, LETTER)
        self.assertEqual({key: record[key] for key in ("kind", "document_type", "job_id", "title", "filename")},
                         {"kind": "document", "document_type": "cover_letter", "job_id": "job",
                          "title": "Alex Test Cover Letter", "filename": "Alex Test Cover Letter.pdf"})
        self.assertNotIn("source_path", record)
        self.assertEqual(record["letter_text"], LETTER)
        self.assertEqual(record["text"].split("\n"), ["Alex Test", CONTACT, today(), *"\n".join(BODY).split("\n")])
        self.assertEqual(self.service.asset_bytes(record["docx_path"]), ("letter.docx", docx))
        self.assertEqual(record["docx_sha256"], hashlib.sha256(docx).hexdigest())
        self.assertEqual(record["sha256"], hashlib.sha256(self.service.asset_bytes(record["pdf_path"])[1]).hexdigest())
        self.assertEqual(DocumentService(self.service.root).list_documents(), [record])
        for key in ("pdf_path", "docx_path"):
            self.assertTrue(self.service.verify(record["id"]))
            stored = self.service.asset(record[key])
            original = stored.read_bytes()
            stored.write_bytes(b"changed")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "changed on disk"):
                self.service.verify(record["id"])
            stored.write_bytes(original)


class LetterFixture(HubFixture):
    """Jobs on separate sites at separate companies, so several can be submitted in one test."""

    job_count = 0
    render = staticmethod(quick_render)  # None renders with LibreOffice.

    def setUp(self):
        super().setUp()
        if self.render:
            renderer = patch("applydesk.documents.render_docx", self.render)
            renderer.start()
            self.addCleanup(renderer.stop)
        self.jobs = [self.save(index, url=f"https://site{index}.example.test/jobs/{index}", company=f"Company {index}")["job_id"]
                     for index in range(4)]

    def row(self, job_id):
        return self.w.store.get("job", job_id)

    def saved_run(self, run):
        """The run record as the upload hook reads it from the database."""
        return self.w.store.get("application_run", run["id"])

    def written(self, run, job_id, text=LETTER):
        """Begin a job and save a letter for it."""
        self.begin(run, job_id)
        return self.letter(run, job_id, text)


class RenderedLetterTests(LetterFixture):
    render = None

    def test_a_letter_becomes_a_pdf_kept_in_the_app_and_staged_for_the_job_in_progress(self):
        profile = self.w.profile()
        profile["identity"].update(phone_country_code="+1", phone="415 555 0101", city="San Jose", region="CA")
        self.w.save_profile(profile)
        run = self.start()
        brief = self.begin(run, self.jobs[0])
        self.assertNotIn("cover_letter", brief)
        saved = self.letter(run, self.jobs[0])
        self.assertEqual(set(saved), {"document_id", "filename", "path", "sha256"})
        record = self.w.docs.get(saved["document_id"])
        self.assertEqual({key: record[key] for key in ("kind", "document_type", "job_id", "title", "filename", "sha256")},
                         {"kind": "document", "document_type": "cover_letter", "job_id": self.jobs[0],
                          "title": "Alex Test Cover Letter", "filename": saved["filename"], "sha256": saved["sha256"]})
        self.assertEqual(saved["filename"], "Alex Test Cover Letter.pdf")
        self.assertTrue(self.w.docs.verify(record["id"]))

        pdf = self.w.docs.asset(record["pdf_path"])
        self.assertTrue(pdf.is_relative_to(self.w.docs.root / record["id"]))  # Stored nowhere but in the app's own data.
        with pdfplumber.open(pdf) as rendered:
            (page,) = rendered.pages
            self.assertEqual((page.width, page.height), (612, 792))
            self.assertEqual(page.extract_text().split("\n")[:4], ["Alex Test", CONTACT, today(), "Dear Hiring Team,"])
            inked = [char for char in page.chars if char["text"].strip()]
            self.assertEqual({round(char["size"], 1) for char in inked}, {11.0})
            self.assertAlmostEqual(min(char["x0"] for char in inked), 72, delta=1)  # One inch from the left edge.
            self.assertLessEqual(max(char["x1"] for char in inked), 612 - 72)
            self.assertAlmostEqual(min(char["top"] for char in inked), 72, delta=4)
        preview = self.w.docs.preview(record["id"])
        self.assertEqual((preview["image_paths"], len(record["image_paths"])), (record["image_paths"], 1))
        self.assertTrue(self.w.docs.asset_bytes(record["image_paths"][0])[1].startswith(b"\x89PNG"))
        listed = {item["id"]: item for item in self.w.state()["documents"]}
        self.assertIn(record["id"], listed)  # Where the window finds it.
        # The window asks every few seconds, so a file's text stays out of its state; the preview reads it.
        self.assertFalse({"text", "blocks", "letter_text"} & set().union(*listed.values()))
        self.assertEqual(listed[record["id"]]["title"], "Alex Test Cover Letter")

        staged = Path(saved["path"])
        self.assertEqual((staged.name, staged.parent, staged.resolve()), (saved["filename"], self.w.staging.root / self.jobs[0] / record["id"], staged))
        self.assertEqual((staged.read_bytes(), staged.stat().st_mode & 0o777), (pdf.read_bytes(), 0o400))
        hashes = self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]
        self.assertEqual(hashes, {brief["resume"]["path"]: brief["resume"]["sha256"], saved["path"]: saved["sha256"]})
        self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), hashes[saved["path"]])

        row = self.row(self.jobs[0])
        self.assertEqual((row["cover_id"], row["cover_state"], row["status"]), (record["id"], "generated", "preparing"))
        self.assertEqual(row["history"][-1]["message"], "Your agent wrote a cover letter for this application.")
        read = self.call("read_document", {"document_id": record["id"]})
        self.assertEqual(read["text"].split("\n"), ["Alex Test", CONTACT, today(), *"\n".join(BODY).split("\n")])
        self.assertEqual((read["kind"], read["document_type"]), ("document", "cover_letter"))
        # The overview lists the library, not one job's letter, so no letter is on offer for another employer.
        self.assertEqual([item["id"] for item in self.call("workspace_overview")["documents"]], ["resume"])
        for private in (str(self.w.root), str(self.w.root.resolve())):  # No path leaves through the window's state.
            self.assertNotIn(private, json.dumps(self.w.state()))

        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.assertEqual((staged.exists(), self.saved_run(run)["in_progress"]), (False, {}))
        self.assertTrue(self.w.docs.verify(record["id"]))  # The letter itself stays for the next time the job begins.

    def test_a_second_letter_replaces_the_first_and_removes_its_files(self):
        run = self.start()
        first = self.written(run, self.jobs[0])
        second = self.letter(run, self.jobs[0], LETTER.replace("Hiring Team", "Company 0 team"))
        for key in ("document_id", "path", "sha256"):
            self.assertNotEqual(second[key], first[key])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.row(self.jobs[0])["cover_state"]), (second["document_id"], "generated"))
        self.assertFalse((self.w.docs.root / first["document_id"]).exists())
        self.assertNotIn(first["document_id"], json.loads(self.w.docs.manifest_path.read_text()))
        self.assertFalse(Path(first["path"]).parent.exists())
        resume = next(path for path in self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"] if Path(path).parent.name == "resume")
        self.assertEqual(list(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), [resume, second["path"]])
        self.assertEqual(hashlib.sha256(Path(second["path"]).read_bytes()).hexdigest(), second["sha256"])
        self.assertTrue(Path(resume).is_file())
        # refresh_job names the letter the job may attach now, for the main agent's review.
        self.assertEqual(self.call("refresh_job", {"run_id": run["id"], "job_id": self.jobs[0]})["cover_letter"], second)
        self.assertIn("Dear Company 0 team,", self.call("read_document", {"document_id": second["document_id"]})["text"])
        with self.assertRaisesRegex(ValueError, "not found"):
            self.call("read_document", {"document_id": first["document_id"]})
        self.assertEqual(len(self.w.docs.list_documents()), 2)  # The resume and the one letter.


class CoverLetterToolTests(LetterFixture):
    def test_a_letter_is_written_only_for_the_job_in_progress_and_never_after_its_submission_is_reserved(self):
        run = self.start()
        with patch.object(DocumentService, "save_letter") as save:
            with self.assertRaisesRegex(ValueError, "not in progress in the run. Call begin_job first"):
                self.letter(run, self.jobs[0])
            self.begin(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "not in progress"):
                self.letter(run, self.jobs[1])
            with self.assertRaisesRegex(ValueError, "earlier agent session"):
                self.call("write_cover_letter", {"run_id": run["id"], "job_id": self.jobs[0], "text": LETTER}, session="b" * 32)
            for arguments in ({"run_id": run["id"], "job_id": self.jobs[0]}, {"run_id": run["id"], "job_id": self.jobs[0], "text": LETTER, "filename": "x.pdf"}):
                with self.subTest(arguments=sorted(arguments)), self.assertRaisesRegex(ValueError, "Expected fields"):
                    self.call("write_cover_letter", arguments)
            for text in ("", " \n ", None, ["Dear Hiring Team,"]):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Pass the whole cover letter as text"):
                    self.letter(run, self.jobs[0], text)
            with self.assertRaisesRegex(ValueError, "at most 6,000 characters"):
                self.letter(run, self.jobs[0], "x" * (MAX_LENGTH + 1))
            self.w.save_profile({**self.w.profile(), "confirmed": False})
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                self.letter(run, self.jobs[0])
            self.w.save_profile({**self.w.profile(), "confirmed": True})
            with self.assertRaisesRegex(ValueError, "refresh_job"):
                self.reserve(run, self.jobs[0])
            self.call("refresh_job", {"run_id": run["id"], "job_id": self.jobs[0]})
            self.reserve(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "A submission is reserved for this job"):
                self.letter(run, self.jobs[0])
            self.record(run, self.jobs[0])
            with self.assertRaisesRegex(ValueError, "not in progress"):
                self.letter(run, self.jobs[0])
            self.call("end_application_run", {"run_id": run["id"]})
            with self.assertRaisesRegex(ValueError, "not open"):
                self.letter(run, self.jobs[0])
        save.assert_not_called()
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.row(self.jobs[0])["cover_state"]), (None, "not_checked"))
        self.assertEqual([record["id"] for record in self.w.docs.list_documents()], ["resume"])

    def test_a_renderer_failure_is_reported_without_file_paths_and_leaves_nothing_behind(self):
        run = self.start()
        self.begin(run, self.jobs[0])
        hashes = self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]
        failure = RuntimeError(f"Document rendering failed: {self.w.docs.root}/letter.docx")
        with patch("applydesk.documents.render_docx", side_effect=failure), self.assertRaises(RuntimeError) as refused:
            self.letter(run, self.jobs[0])
        self.assertEqual(str(refused.exception), "ApplyDesk could not make a PDF of the cover letter. Record needs_input and "
                                                 "tell the user that the cover letter could not be created.")
        self.assertEqual([path.name for path in self.w.docs.root.iterdir() if path.is_dir()], ["resume"])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), (None, hashes))
        with patch.object(self.w.staging, "stage", side_effect=RuntimeError("ApplyDesk's upload folder is a link.")):
            with self.assertRaisesRegex(RuntimeError, "upload folder is a link"):
                self.letter(run, self.jobs[0])
        self.assertEqual([record["id"] for record in self.w.docs.list_documents()], ["resume"])
        self.assertEqual((self.row(self.jobs[0])["cover_id"], self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), (None, hashes))
        self.assertEqual(self.letter(run, self.jobs[0])["filename"], "Alex Test Cover Letter.pdf")  # The next try is unaffected.

    def test_begin_job_offers_a_letter_already_written_while_it_still_verifies(self):
        run = self.start()
        saved = self.written(run, self.jobs[0])
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        brief = self.begin(run, self.jobs[0])
        letter = brief["cover_letter"]
        self.assertEqual(set(letter), {"document_id", "filename", "path", "sha256", "text"})
        self.assertEqual({key: letter[key] for key in ("document_id", "filename", "sha256")},
                         {key: saved[key] for key in ("document_id", "filename", "sha256")})
        self.assertEqual(letter["text"], LETTER)  # As the agent passed it, without the letterhead ApplyDesk printed above it.
        self.assertEqual(hashlib.sha256(Path(letter["path"]).read_bytes()).hexdigest(), letter["sha256"])
        self.assertEqual(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"],
                         {brief["resume"]["path"]: brief["resume"]["sha256"], letter["path"]: letter["sha256"]})
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.assertNotIn("cover_letter", self.begin(run, self.jobs[1]))  # A letter belongs to one job.
        self.finish(run, self.jobs[1], "needs_input", "Which team?")
        record = self.w.docs.get(saved["document_id"])
        for key in ("pdf_path", "docx_path"):
            stored = self.w.docs.asset(record[key])
            original = stored.read_bytes()
            stored.write_bytes(b"changed")
            with self.subTest(key=key):
                brief = self.begin(run, self.jobs[0])  # A damaged letter is not offered, and it does not block the job.
                self.assertNotIn("cover_letter", brief)
                self.assertEqual(list(self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), [brief["resume"]["path"]])
                self.finish(run, self.jobs[0], "needs_input", "Which team?")
            stored.write_bytes(original)
        self.w.docs.asset(record["pdf_path"]).write_bytes(b"changed")
        self.begin(run, self.jobs[0])
        again = self.letter(run, self.jobs[0])  # Writing it again replaces the damaged one.
        self.assertEqual(self.row(self.jobs[0])["cover_id"], again["document_id"])
        self.assertNotIn(saved["document_id"], self.w.docs.manifest)

    def test_claude_codes_upload_hook_allows_the_letter_only_while_the_job_may_attach_it(self):
        """The hook reads the saved run on its own, so it is run here exactly as Claude Code runs it."""
        def allowed(path):
            call = {"tool_name": "mcp__claude-in-chrome__file_upload", "tool_input": {"paths": [path], "ref": "ref_1"}}
            done = subprocess.run([sys.executable, "-I", str(UPLOAD_HOOK)], input=json.dumps(call), capture_output=True, text=True,
                                  timeout=10, env={**os.environ, "APPLYDESK_DATA_DIR": str(self.w.root)})
            return done.returncode == 0
        run = self.start()
        first = self.written(run, self.jobs[0])
        self.assertTrue(allowed(first["path"]))
        second = self.letter(run, self.jobs[0])
        self.assertEqual((allowed(first["path"]), allowed(second["path"])), (False, True))
        self.finish(run, self.jobs[0], "needs_input", "Which team?")
        self.assertFalse(allowed(second["path"]))
        again = self.begin(run, self.jobs[0])["cover_letter"]
        self.assertTrue(allowed(again["path"]))
        self.assertFalse(allowed(str(self.w.docs.asset(self.w.docs.get(again["document_id"])["pdf_path"]))))  # Never the stored file.

    def test_a_letter_from_an_older_version_is_neither_offered_nor_deleted(self):
        old = self.document("old-letter", "document")
        self.w.docs._save({**old, "document_type": "cover", "job_id": self.jobs[0]})
        self.w.store.job(self.jobs[0], cover_id="old-letter", cover_state="required")
        run = self.start()
        self.assertNotIn("cover_letter", self.begin(run, self.jobs[0]))
        saved = self.letter(run, self.jobs[0])
        self.assertEqual(self.row(self.jobs[0])["cover_id"], saved["document_id"])
        self.assertTrue((self.w.docs.root / "old-letter/original.pdf").is_file())


class LetterUseTests(LetterFixture):
    def state(self, job_id):
        return self.row(job_id)["cover_state"]

    def test_a_letter_counts_as_used_once_the_form_was_sent_or_filled(self):
        run = self.start(count=4)
        sent, unknown, waiting, refused = self.jobs
        self.written(run, sent)
        self.reserve(run, sent)
        self.assertEqual(self.state(sent), "generated")
        self.record(run, sent)
        self.written(run, unknown)
        self.reserve(run, unknown)
        self.record(run, unknown, "unknown", "")
        self.written(run, waiting)
        self.finish(run, waiting, "needs_input", "Which team?")
        self.written(run, refused)
        self.reserve(run, refused)
        self.record(run, refused, "not_sent", "Phone number is required.")
        self.assertEqual([self.state(job) for job in self.jobs], ["used", "used", "generated", "generated"])
        self.reserve(run, refused)
        self.record(run, refused)
        self.assertEqual(self.state(refused), "used")
        run = self.start(mode="fill_only")
        self.begin(run, waiting)  # The letter written earlier is offered again and left on the filled form.
        self.finish(run, waiting, "filled", "Ready to submit.")
        self.assertEqual(self.state(waiting), "used")
        self.begin(run, waiting)
        earlier = self.row(waiting)["cover_id"]
        self.letter(run, waiting)  # A letter that replaces a used one has not been on any form yet.
        self.assertEqual((self.state(waiting), earlier in self.w.docs.manifest), ("generated", False))

    def test_a_click_left_in_flight_counts_the_letter_as_used_and_an_unfinished_form_does_not(self):
        reserved, unfinished, restarted, earlier = self.jobs
        run = self.start()
        self.written(run, reserved)
        self.reserve(run, reserved)
        self.call("end_application_run", {"run_id": run["id"]})
        run = self.start()
        self.written(run, unfinished)
        self.call("end_application_run", {"run_id": run["id"]})
        run = self.start()
        self.written(run, restarted)
        self.reserve(run, restarted)
        HubRuns(self.w.agent)  # What ApplyDesk builds at startup: the open run is interrupted mid-click.
        self.assertEqual([self.state(job) for job in self.jobs[:3]], ["used", "generated", "used"])
        # A reserved click that an earlier version left without an open run is settled at startup too.
        self.w.store.job(earlier, cover_id="letter", cover_state="generated", status="submitting")
        attempt = {"id": "attempt", "run_id": "earlier", "job_id": earlier, "status": "submitting", "started_at": "2026-01-01T00:00:00+00:00"}
        self.w.store.put("submission_attempt", attempt_key(self.row(earlier)), attempt)
        HubRuns(self.w.agent)
        self.assertEqual((self.row(earlier)["status"], self.state(earlier)), ("submission_unknown", "used"))

    def test_a_skipped_job_keeps_its_letter_for_when_its_link_is_added_again(self):
        run = self.start()
        saved = self.written(run, self.jobs[0])
        self.finish(run, self.jobs[0])
        row = self.row(self.jobs[0])
        self.assertEqual((bool(row["removed_at"]), row["cover_id"], row["cover_state"]), (True, saved["document_id"], "generated"))
        self.assertTrue(self.w.docs.verify(saved["document_id"]))
        self.w.add_job({"url": "https://site0.example.test/jobs/0"})
        self.assertEqual(self.begin(run, self.jobs[0])["cover_letter"]["document_id"], saved["document_id"])

    def test_deleting_the_letter_waits_for_the_job_and_then_resets_it(self):
        run = self.start(mode="fill_only")
        saved = self.written(run, self.jobs[0])
        deletion = DocumentDeletion(self.w)
        with self.assertRaisesRegex(ValueError, JOB_IN_PROGRESS):
            deletion.delete({"document_id": saved["document_id"]})
        self.finish(run, self.jobs[0], "filled", "Ready to submit.")
        self.assertEqual(self.state(self.jobs[0]), "used")
        deletion.delete({"document_id": saved["document_id"]})
        row = self.row(self.jobs[0])
        self.assertEqual((row["cover_id"], row["cover_state"], row["status"]), (None, "not_checked", "needs_review"))
        self.assertIn("A file was deleted: Alex Test Cover Letter.pdf. Check the filled form.", row["exceptions"])
        self.assertFalse((self.w.docs.root / saved["document_id"]).exists())
        self.assertNotIn("cover_letter", self.begin(self.start(), self.jobs[0]))


class WindowLetterTests(AgentServerFixture):
    """The agent's call arrives over the helper's HTTP endpoint, and the app's own window shows the letter it left."""

    def setUp(self):
        """A confirmed synthetic applicant with one resume; pages are not rendered here."""
        super().setUp()
        profile = self.workspace.profile()
        profile["identity"].update(legal_name="Alex Test", email="alex@example.test")
        self.workspace.save_profile({**profile, "confirmed": True})
        stored_document(self.workspace.docs, "resume", "resume")
        self.workspace.resumes.add("resume")
        renderer = patch("applydesk.documents.render_docx", quick_render)
        renderer.start()
        self.addCleanup(renderer.stop)

    def tool(self, name, data):
        """One tool call as the MCP helper sends it."""
        headers = {"Authorization": "Bearer " + self.server.token, "Content-Type": "application/json", "X-ApplyDesk-Session": "c" * 32}
        return self.send("POST", "/api/agent/" + name, json.dumps(data), headers)

    def test_the_window_previews_and_downloads_a_letter_saved_through_the_helper(self):
        listing = {"url": "https://careers.example.test/jobs/1", "company": "Example Co", "title": "Hardware Engineer", "description": DESCRIPTION}
        job = self.tool("save_job", listing)[1]["result"]["job_id"]
        run = self.tool("start_application_run", {"request": "Hardware roles", "count": 1, "mode": "submit", "locations": []})[1]["result"]
        named = {"run_id": run["id"], "job_id": job}
        self.assertEqual(self.tool("begin_job", {**named, "resume_id": "resume"})[0], 200)
        self.assertEqual(self.tool("write_cover_letter", {**named, "text": "x" * (MAX_LENGTH + 1)}),
                         (400, {"error": "A cover letter may be at most 6,000 characters; this one has 6,001. Shorten it and save it again."}))
        failure = RuntimeError(f"Document rendering failed: {self.workspace.docs.root}/letter.docx")
        with patch("applydesk.documents.render_docx", side_effect=failure):
            status, refused = self.tool("write_cover_letter", {**named, "text": LETTER})
        self.assertEqual((status, str(self.root) in refused["error"], "could not make a PDF" in refused["error"]), (400, False, True))
        status, reply = self.tool("write_cover_letter", {**named, "text": LETTER})
        saved = reply["result"]
        self.assertEqual((status, set(saved), saved["filename"]), (200, {"document_id", "filename", "path", "sha256"}, "Alex Test Cover Letter.pdf"))

        status, shown = self.window("GET", f"/api/document?id={saved['document_id']}&preview=1")
        self.assertEqual((status, shown["kind"], shown["title"], len(shown["image_paths"])), (200, "document", "Alex Test Cover Letter", 1))
        files = {key: self.window("GET", "/asset/" + shown[key]) for key in ("pdf_path", "docx_path")}  # Download PDF and Download DOCX.
        self.assertEqual([status for status, _ in files.values()], [200, 200])
        self.assertEqual(hashlib.sha256(files["pdf_path"][1]).hexdigest(), saved["sha256"])
        self.assertEqual(docx_paragraphs(BytesIO(files["docx_path"][1]))[-3:], BODY)
        self.assertTrue(self.window("GET", "/asset/" + shown["image_paths"][0])[1].startswith(b"\x89PNG"))
        self.assertEqual(self.window("GET", "/asset/" + saved["document_id"] + "/letter.docx", Cookie="")[0], 403)
        state = self.window("GET", "/api/state")[1]
        (row,) = state["jobs"]
        self.assertEqual((row["cover_id"], row["cover_state"]), (saved["document_id"], "generated"))
        self.assertEqual([item["id"] for item in state["documents"] if item["kind"] == "document"], [saved["document_id"]])
        for private in (str(self.root), str(self.root.resolve())):  # The staged path is for the agent alone.
            self.assertNotIn(private, json.dumps(state))


if __name__ == "__main__":
    unittest.main()
