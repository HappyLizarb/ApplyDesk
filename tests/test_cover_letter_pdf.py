"""Cover letter layout, storage and downloads from the same generated PDF."""

from datetime import date
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pdfplumber

from agent_server_helpers import AgentServerFixture
from applydesk.cover_letter import FONTS, MAX_LENGTH, applicant_name, letter_name, letter_paragraphs, letter_pdf, letter_text
from applydesk.documents import DocumentService
from hub_fixture import DESCRIPTION, LETTER, HubFixture
from workspace_fixture import stored_document

IDENTITY = {"legal_name": "Alex Test", "family_name": "", "email": "alex@example.test", "phone_country_code": "+1",
            "phone": "415 555 0101", "city": "San Jose", "region": "CA"}
CONTACT = "alex@example.test | +1 415 555 0101 | San Jose, CA"


def today():
    """The local date on the business letter."""
    day = date.today()
    return f"{day:%B} {day.day}, {day.year}"


def lines(pdf):
    """Read lines from the actual PDF, ignoring line-end whitespace."""
    with pdfplumber.open(BytesIO(pdf)) as document:
        return [line.strip() for page in document.pages for line in page.extract_text().splitlines()]


class LetterDocumentTests(unittest.TestCase):
    def test_the_letter_has_a_letterhead_todays_date_and_the_text_in_plain_business_format(self):
        """One-inch margins on US Letter, with only the applicant's name in bold."""
        pdf = letter_pdf(IDENTITY, LETTER)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        content = lines(pdf)
        self.assertEqual(content[:3], ["Alex Test", CONTACT, today()])
        self.assertEqual(" ".join(content[3:]), " ".join(LETTER.split()))
        with pdfplumber.open(BytesIO(pdf)) as document:
            page, = document.pages
            self.assertEqual((page.width, page.height), (612, 792))
            ink = [char for char in page.chars if char["text"].strip()]
            self.assertEqual({round(char["size"], 1) for char in ink}, {11.0})
            self.assertAlmostEqual(min(char["x0"] for char in ink), 72, delta=1)
            self.assertLessEqual(max(char["x1"] for char in ink), 540)
            self.assertAlmostEqual(min(char["top"] for char in ink), 72, delta=4)
            bold = "".join(char["text"] for char in ink if "bold" in char["fontname"].lower())
            self.assertEqual(bold, "AlexTest")

    def test_blank_profile_fields_are_left_out_of_the_letterhead(self):
        """A calling code alone does not count as a phone number."""
        for changes, contact in (({"phone": ""}, "alex@example.test | San Jose, CA"),
                                 ({"phone_country_code": "", "city": ""}, "alex@example.test | 415 555 0101 | CA"),
                                 ({"email": "", "region": ""}, "+1 415 555 0101 | San Jose"),
                                 ({"email": " ", "phone": "", "city": "", "region": ""}, None)):
            with self.subTest(changes=changes):
                expected = ["Alex Test", *([contact] if contact else []), today(), "Hello"]
                self.assertEqual(lines(letter_pdf({**IDENTITY, **changes}, "Hello")), expected)
        nameless = {**IDENTITY, "legal_name": ""}
        self.assertEqual(lines(letter_pdf(nameless, "Hello")), [CONTACT, today(), "Hello"])
        self.assertEqual(lines(letter_pdf(dict.fromkeys(IDENTITY, ""), "Hello")), [today(), "Hello"])

    def test_the_name_is_the_legal_name_with_the_family_name_added_only_when_it_is_missing(self):
        """Keep names intact, adding a missing surname exactly once."""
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
        """A paragraph gap must be larger than the gap between two lines of one address."""
        text = "\n\n  Dear Hiring Team,  \r\n\r\nFirst line\twith   spaces\nsecond line\r\n   \n\t\n\nSincerely,\rAlex Test\n\n"
        paragraphs = [["Dear Hiring Team,"], ["First line with spaces", "second line"], ["Sincerely,", "Alex Test"]]
        self.assertEqual(letter_paragraphs(text), paragraphs)
        tidy = "Dear Hiring Team,\n\nFirst line with spaces\nsecond line\n\nSincerely,\nAlex Test"
        self.assertEqual((letter_text(text), letter_text(tidy)), (tidy, tidy))  # What the agent is handed back.
        pdf = letter_pdf(IDENTITY, text)
        self.assertEqual(lines(pdf)[3:], ["Dear Hiring Team,", "First line with spaces", "second line", "Sincerely,", "Alex Test"])
        self.assertEqual(lines(letter_pdf(IDENTITY, tidy)), lines(pdf))
        with pdfplumber.open(BytesIO(pdf)) as document:
            body = document.pages[0].extract_text_lines(return_chars=False)[3:]
            gaps = [b["top"] - a["top"] for a, b in zip(body, body[1:])]
            self.assertGreater(min(gaps[0], gaps[2]), max(gaps[1], gaps[3]))

    def test_markup_and_unprintable_characters_stay_plain_text(self):
        """Neither letterhead nor body may interpret applicant text as markup."""
        hostile = 'I test <b>boards</b> & write "Python" \'scripts\' ]]> &amp; <!-- x --> \x00\x07\ud83d.'
        shown = 'I test <b>boards</b> & write "Python" \'scripts\' ]]> &amp; <!-- x --> .'
        identity = {**IDENTITY, "legal_name": 'Alex <b>"Test"</b> & Co\x00', "email": "alex@example.test\x0b"}
        pdf = letter_pdf(identity, "Dear Hiring Team,\n\n" + hostile)
        self.assertEqual(lines(pdf), ['Alex <b>"Test"</b> & Co', CONTACT, today(), "Dear Hiring Team,", shown])

    def test_a_letter_without_text_or_over_the_limit_is_refused_with_a_sentence(self):
        """Reject empty and excessive input before producing a document."""
        for text in ("", "  \n\t ", "\x00\x01", None, 5, ["Dear Hiring Team,"]):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Pass the whole cover letter as text"):
                letter_pdf(IDENTITY, text)
        with self.assertRaisesRegex(ValueError, "at most 6,000 characters; this one has 6,001"):
            letter_pdf(IDENTITY, "x" * (MAX_LENGTH + 1))

    def test_names_and_punctuation_survive_the_embedded_font(self):
        """A reader should extract the applicant's name without replacement glyphs."""
        text = "I’m applying — I design circuits for cafés."
        name = "Zoë García"
        pdf = letter_pdf({**IDENTITY, "legal_name": name}, text)
        self.assertEqual(lines(pdf), [name, CONTACT, today(), text])
        identity = {**IDENTITY, "legal_name": "李明 García"}
        if (FONTS / "Arial Unicode.ttf").is_file():
            self.assertEqual(lines(letter_pdf(identity, text)), [identity["legal_name"], CONTACT, today(), text])

    def test_missing_supplemental_fonts_allow_western_names_but_never_drop_glyphs(self):
        """When only built-in fonts are available, flag text they cannot display."""
        with tempfile.TemporaryDirectory() as empty, patch("applydesk.cover_letter.FONTS", Path(empty)):
            self.assertEqual(lines(letter_pdf(IDENTITY, "I’m applying.")), ["Alex Test", CONTACT, today(), "I’m applying."])
            with self.assertRaisesRegex(ValueError, "fonts cannot display"):
                letter_pdf({**IDENTITY, "legal_name": "李明"}, "Hello")

    def test_a_long_unbroken_word_wraps_and_paginates_without_clipping(self):
        """The maximum-length letter must fit its margins and retain every character."""
        text = "x" * MAX_LENGTH
        pdf = letter_pdf(IDENTITY, text)
        self.assertEqual("".join(lines(pdf)[3:]), text)
        with pdfplumber.open(BytesIO(pdf)) as document:
            self.assertGreater(len(document.pages), 1)
            for page in document.pages:
                self.assertGreaterEqual(min(c["x0"] for c in page.chars), 71)
                self.assertLessEqual(max(c["x1"] for c in page.chars), 541)
                self.assertGreaterEqual(min(c["top"] for c in page.chars), 68)
                self.assertLessEqual(max(c["bottom"] for c in page.chars), 724)


class LetterStorageTests(unittest.TestCase):
    def setUp(self):
        """A private documents folder with nothing saved."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = DocumentService(Path(temp.name))

    def test_invalid_data_and_preview_failure_leave_no_unfinished_document(self):
        """Reject invalid bytes before previewing and roll back an interrupted preview."""
        with patch("applydesk.documents.render_pdf", side_effect=RuntimeError("Document rendering failed.")):
            with self.assertRaisesRegex(RuntimeError, "rendering failed"):
                self.service.save_letter("job", "Letter.pdf", letter_pdf(IDENTITY, LETTER), LETTER)
        with patch("applydesk.documents.render_pdf") as render, self.assertRaisesRegex(ValueError, "does not contain a PDF"):
            self.service.save_letter("job", "Letter.pdf", b"invalid", LETTER)
        render.assert_not_called()
        self.assertEqual([path for path in self.service.root.iterdir() if path.is_dir()], [])
        self.assertEqual(self.service.manifest, {})

    def test_a_saved_letter_is_a_generated_document_that_verifies_until_the_pdf_changes(self):
        """Persist one PDF and its preview, with the agent's original paragraphs stored separately."""
        pdf = letter_pdf(IDENTITY, LETTER)
        record = self.service.save_letter("job", "Alex Test Cover Letter.pdf", pdf, LETTER)
        self.assertEqual({key: record[key] for key in ("kind", "document_type", "job_id", "title", "filename")},
                         {"kind": "document", "document_type": "cover_letter", "job_id": "job",
                          "title": "Alex Test Cover Letter", "filename": "Alex Test Cover Letter.pdf"})
        self.assertNotIn("source_path", record)
        self.assertEqual(record["letter_text"], LETTER)
        self.assertEqual(record["text"].splitlines(), lines(pdf))
        self.assertEqual(self.service.asset_bytes(record["pdf_path"]), ("letter.pdf", pdf))
        self.assertEqual(record["sha256"], hashlib.sha256(pdf).hexdigest())
        reopened = DocumentService(self.service.root)
        self.assertEqual(reopened.manifest, {record["id"]: record})
        self.assertTrue(reopened.verified_upload(reopened.get(record["id"])))
        files = {str(f.relative_to(reopened.root)) for f in (reopened.root / record["id"]).rglob("*") if f.is_file()}
        self.assertEqual(files, {record["pdf_path"], *record["image_paths"]})
        reopened.asset(record["pdf_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            reopened.verified_upload(reopened.get(record["id"]))


class RenderedLetterTests(HubFixture):
    def test_generated_letter_is_available_to_this_job_and_staged_for_it_alone(self):
        """The staged bytes must match the verified file and the active job's upload manifest."""
        profile = self.w.profile()
        profile["identity"].update(IDENTITY)
        self.w.save_profile(profile)
        run, job_id = self.start(), self.jobs[0]
        brief = self.begin(run, job_id)
        self.assertNotIn("cover_letter", brief)
        saved = self.letter(run, job_id)
        self.assertEqual(set(saved), {"document_id", "filename", "path", "sha256"})
        self.assertEqual(saved["filename"], "Alex Test Cover Letter.pdf")
        record = self.w.docs.get(saved["document_id"])
        self.assertEqual((record["job_id"], record["filename"], record["sha256"]), (job_id, saved["filename"], saved["sha256"]))
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get(record["id"])))
        pdf = self.w.docs.asset(record["pdf_path"])
        self.assertTrue(pdf.is_relative_to(self.w.docs.root / record["id"]))
        staged = Path(saved["path"])
        self.assertEqual(staged, self.w.staging.root / job_id / record["id"] / saved["filename"])
        self.assertEqual((staged.resolve(), staged.read_bytes(), staged.stat().st_mode & 0o777), (staged, pdf.read_bytes(), 0o400))
        hashes = self.w.store.get("application_run", run["id"])["in_progress"][job_id]["upload_hashes"]
        self.assertEqual(hashes, {brief["resume"]["path"]: brief["resume"]["sha256"], saved["path"]: saved["sha256"]})
        self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), hashes[saved["path"]])
        row = self.w.store.get("job", job_id)
        self.assertEqual((row["cover_id"], row["cover_state"], row["status"]), (record["id"], "generated", "preparing"))
        self.assertEqual(row["history"][-1]["message"], "Your agent wrote a cover letter for this application.")
        self.finish(run, job_id, "needs_input", "Which team?")
        self.assertEqual((staged.exists(), self.w.store.get("application_run", run["id"])["in_progress"]), (False, {}))
        self.assertTrue(self.w.docs.verified_upload(self.w.docs.get(record["id"])))

    def test_text_and_previews_are_served_only_where_needed(self):
        """The window receives metadata while read_document includes the full extracted letter."""
        run = self.start()
        self.w.save_profile({**self.w.profile(), "identity": IDENTITY})
        self.begin(run, self.jobs[0])
        saved = self.letter(run, self.jobs[0])
        record = self.w.docs.get(saved["document_id"])
        preview = self.w.docs.preview(record["id"])
        self.assertEqual((preview["image_paths"], len(record["image_paths"])), (record["image_paths"], 1))
        self.assertTrue(self.w.docs.asset_bytes(record["image_paths"][0])[1].startswith(b"\x89PNG"))
        listed = {item["id"]: item for item in self.w.state()["documents"]}
        self.assertIn(record["id"], listed)  # Where the window finds it.
        # The window asks every few seconds, so a file's text stays out of its state; the preview reads it.
        self.assertFalse({"text", "blocks", "letter_text"} & set().union(*listed.values()))
        self.assertEqual(listed[record["id"]]["title"], "Alex Test Cover Letter")

        read = self.call("read_document", {"document_id": record["id"]})
        self.assertEqual(read["text"].splitlines()[:3], ["Alex Test", CONTACT, today()])
        self.assertEqual(" ".join(read["text"].splitlines()[3:]), " ".join(LETTER.split()))
        self.assertEqual((read["kind"], read["document_type"]), ("document", "cover_letter"))
        # The overview lists the library, not one job's letter, so no letter is on offer for another employer.
        self.assertEqual([item["id"] for item in self.call("workspace_overview")["documents"]], ["resume"])
        for private in (str(self.w.root), str(self.w.root.resolve())):  # No path leaves through the window's state.
            self.assertNotIn(private, json.dumps(self.w.state()))


class WindowLetterTests(AgentServerFixture):
    """The agent's call arrives over the helper's HTTP endpoint, and the app's own window shows the letter it left."""

    def setUp(self):
        """A confirmed synthetic applicant with one resume."""
        super().setUp()
        profile = self.workspace.profile()
        profile["identity"].update(legal_name="Alex Test", email="alex@example.test")
        self.workspace.save_profile({**profile, "confirmed": True})
        stored_document(self.workspace.docs, "resume", "resume")
        self.workspace.resumes.add("resume")

    def tool(self, name, data):
        """One tool call as the MCP helper sends it."""
        headers = {"Authorization": "Bearer " + self.server.token, "Content-Type": "application/json", "X-ApplyDesk-Session": "c" * 32}
        return self.send("POST", "/api/agent/" + name, json.dumps(data), headers)

    def test_the_window_previews_and_downloads_a_letter_saved_through_the_helper(self):
        """The authenticated download matches the exact bytes returned to the agent."""
        listing = {"url": "https://careers.example.test/jobs/1", "company": "Example Co", "title": "Hardware Engineer", "description": DESCRIPTION}
        job = self.tool("save_job", listing)[1]["result"]["job_id"]
        run = self.tool("start_application_run", {"request": "Hardware roles", "count": 1, "mode": "submit", "locations": []})[1]["result"]
        named = {"run_id": run["id"], "job_id": job}
        self.assertEqual(self.tool("begin_job", {**named, "resume_id": "resume"})[0], 200)
        self.assertEqual(self.tool("write_cover_letter", {**named, "text": "x" * (MAX_LENGTH + 1)}),
                         (400, {"error": "A cover letter may be at most 6,000 characters; this one has 6,001. Shorten it and save it again."}))
        failure = RuntimeError(f"Document rendering failed: {self.workspace.docs.root}/letter.pdf")
        with patch("applydesk.documents.render_pdf", side_effect=failure):
            status, refused = self.tool("write_cover_letter", {**named, "text": LETTER})
        self.assertEqual((status, str(self.root) in refused["error"], "could not make a PDF" in refused["error"]), (400, False, True))
        status, reply = self.tool("write_cover_letter", {**named, "text": LETTER})
        saved = reply["result"]
        self.assertEqual((status, set(saved), saved["filename"]), (200, {"document_id", "filename", "path", "sha256"}, "Alex Test Cover Letter.pdf"))

        status, shown = self.window("GET", f"/api/document?id={saved['document_id']}&preview=1")
        self.assertEqual((status, shown["kind"], shown["title"], len(shown["image_paths"])), (200, "document", "Alex Test Cover Letter", 1))
        status, pdf = self.window("GET", "/asset/" + shown["pdf_path"])
        self.assertEqual(status, 200)
        self.assertEqual(hashlib.sha256(pdf).hexdigest(), saved["sha256"])
        self.assertEqual(" ".join(lines(pdf)[3:]), " ".join(LETTER.split()))
        self.assertTrue(self.window("GET", "/asset/" + shown["image_paths"][0])[1].startswith(b"\x89PNG"))
        self.assertEqual(self.window("GET", "/asset/" + shown["pdf_path"], Cookie="")[0], 403)
        state = self.window("GET", "/api/state")[1]
        (row,) = state["jobs"]
        self.assertEqual((row["cover_id"], row["cover_state"]), (saved["document_id"], "generated"))
        self.assertEqual([item["id"] for item in state["documents"] if item["kind"] == "document"], [saved["document_id"]])
        for private in (str(self.root), str(self.root.resolve())):  # The staged path is for the agent alone.
            self.assertNotIn(private, json.dumps(state))


if __name__ == "__main__":
    unittest.main()
