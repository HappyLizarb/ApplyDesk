"""Upload staging: read-only copies of exactly the files the job in progress may attach, and nothing once it ends."""

import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from applydesk.hub_runs import HubRuns
from applydesk.upload_staging import UploadStaging, staging_root, upload_name
from hub_fixture import HubFixture
from test_documents import legacy_upload, saved_letter


class StagingRootTests(unittest.TestCase):
    def setUp(self):
        """A synthetic home folder stands in for the user's own, which is never touched."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home"
        (self.home / "Library/Application Support").mkdir(parents=True)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def test_a_data_folder_in_application_support_is_staged_in_the_users_caches(self):
        """Claude Code may not read Application Support/ApplyDesk*, so the copies cannot live beside that data."""
        data = self.home / "Library/Application Support/ApplyDesk"
        digest = hashlib.sha256(str(data).encode()).hexdigest()[:8]
        self.assertEqual(staging_root(data), self.home / "Library/Caches/ApplyDesk/uploads" / ("ApplyDesk-" + digest))
        sibling = staging_root(self.home / "Library/Application Support/ApplyDesk-test")
        self.assertEqual(sibling.parent, staging_root(data).parent)
        self.assertRegex(sibling.name, r"^ApplyDesk-test-[0-9a-f]{8}$")
        self.assertNotEqual(sibling.name[-8:], digest)

    def test_any_other_data_folder_is_staged_beside_its_data_under_its_resolved_path(self):
        """The upload hook compares resolved paths as text, as /var and /private/var differ on a Mac."""
        data, link = self.home / "development data", self.home / "link to data"
        data.mkdir()
        link.symlink_to(data, target_is_directory=True)
        for given in (data, link, str(link)):
            self.assertEqual(staging_root(given), data / "uploads")

    def test_copies_for_the_installed_app_land_in_caches_inside_folders_only_the_user_can_open(self):
        data = self.home / "Library/Application Support/ApplyDesk"
        data.mkdir()
        staging = UploadStaging(data)
        path = Path(staging.stage("document-1", "Resume.pdf", b"synthetic"))
        self.assertEqual(path, staging_root(data) / "document-1/Resume.pdf")
        made = [folder for folder in path.parents if folder.is_relative_to(self.home / "Library/Caches")]
        self.assertEqual((len(made), {folder.stat().st_mode & 0o777 for folder in made}), (5, {0o700}))
        self.assertEqual(list(data.iterdir()), [])
        staging.clear()
        self.assertEqual(list(staging.root.parent.iterdir()), [])


class UploadStagingTests(unittest.TestCase):
    def setUp(self):
        """A private temporary data folder; staging beside it needs no home folder."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name).resolve()
        self.staging = UploadStaging(temp.name)

    def test_a_staged_file_is_a_private_read_only_copy_under_its_document_id(self):
        path = Path(self.staging.stage("document-1", "Jane Example — Resume.PDF", b"synthetic resume"))
        self.assertEqual(path, self.data / "uploads/document-1/Jane Example — Resume.PDF")
        self.assertEqual(path.read_bytes(), b"synthetic resume")
        # Chrome's upload tool refuses links and files with several hard links.
        self.assertEqual((path.resolve(), path.is_symlink(), path.stat().st_nlink), (path, False, 1))
        self.assertEqual([item.stat().st_mode & 0o777 for item in (path, path.parent, self.staging.root)], [0o400, 0o700, 0o700])
        again = self.staging.stage("document-1", "Jane Example — Resume.PDF", b"newer bytes")
        self.assertEqual((again, path.read_bytes()), (str(path), b"newer bytes"))

    def test_two_documents_with_one_file_name_do_not_collide(self):
        first, second = (Path(self.staging.stage(identity, "Transcript.pdf", identity.encode())) for identity in ("one", "two"))
        self.assertEqual((first.name, second.name), ("Transcript.pdf", "Transcript.pdf"))
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"one", b"two"))

    def test_clearing_removes_every_copy_and_is_fine_when_nothing_is_there(self):
        self.staging.clear()
        for identity in ("one", "two"):
            self.staging.stage(identity, "Resume.pdf", b"synthetic")
        self.staging.clear()
        self.assertFalse(self.staging.root.exists())
        self.staging.clear()
        self.assertEqual([path.name for path in self.data.iterdir()], [])

    def test_a_link_in_the_folders_place_is_removed_and_never_followed(self):
        elsewhere = self.data / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "keep.txt").write_text("keep")
        self.staging.root.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, "is a link"):
            self.staging.stage("one", "Resume.pdf", b"synthetic")
        self.staging.clear()
        self.assertEqual(([path.name for path in elsewhere.iterdir()], self.staging.root.is_symlink()), (["keep.txt"], False))
        self.assertEqual(Path(self.staging.stage("one", "Resume.pdf", b"synthetic")).read_bytes(), b"synthetic")

    def test_a_link_above_the_folder_is_neither_written_through_nor_cleared_through(self):
        # As when the app's Caches folder, or its uploads folder, was replaced by a link to somewhere else.
        elsewhere = self.data / "elsewhere"
        staging = UploadStaging(self.data)
        victim = elsewhere / staging.root.name / "one"
        victim.mkdir(parents=True)
        (victim / "Kept.pdf").write_bytes(b"not ApplyDesk's")
        link = self.data / "linked"
        link.symlink_to(elsewhere, target_is_directory=True)
        staging.root = link / staging.root.name  # The folder as it would be reached through that link.
        with self.assertRaisesRegex(RuntimeError, "is a link"):
            staging.stage("one", "Resume.pdf", b"synthetic")
        staging.clear()
        self.assertEqual((victim / "Kept.pdf").read_bytes(), b"not ApplyDesk's")

    def test_a_document_id_that_is_not_one_plain_folder_name_is_refused(self):
        for identity in ("", ".", "..", "../outside", "one/two", "/absolute", ".hidden"):
            with self.subTest(identity=identity), self.assertRaisesRegex(ValueError, "not found"):
                self.staging.stage(identity, "Resume.pdf", b"synthetic")
        self.assertEqual([path.name for path in self.data.iterdir()], [])

    def test_a_file_name_is_made_safe_as_one_path_component(self):
        kept = ("Jane Example — Resume.PDF", "my.resume.v2.pdf", "Résumé <final>.pdf", "Resume")
        changed = {"folder/Resume.pdf": "folder-Resume.pdf", "..\\Resume.pdf": "-Resume.pdf", ".hidden.pdf": "hidden.pdf",
                   "..pdf": "Document.pdf", " .pdf": "Document.pdf", "Res\x00ume.pdf": "Resume.pdf", "": "Document", "..": "Document",
                   # An accent typed as its own character joins its letter, so the path has one spelling for the upload hook.
                   "Re\u0301sume\u0301.pdf": "R\u00e9sum\u00e9.pdf"}
        for given, expected in {**dict(zip(kept, kept)), **changed}.items():
            with self.subTest(given=given):
                self.assertEqual(upload_name(given), expected)
                self.assertEqual(upload_name(expected), expected)
                self.assertEqual(Path(self.staging.stage("one", given, b"synthetic")).name, expected)
        long = upload_name("é" * 300 + ".pdf")
        self.assertEqual((long[:1], long[-4:], len(long.encode()) <= 255), ("é", ".pdf", True))
        self.assertTrue(Path(self.staging.stage("one", "é" * 300 + ".pdf", b"synthetic")).is_file())


class JobUploadTests(HubFixture):
    """Follow the staged copies through a job, as the upload hook finds them in the saved run."""

    job_count = 3

    def link_transcripts(self, *schools):
        """Give each school an original PDF transcript."""
        for school in schools:
            self.document("transcript-" + school, "transcript")
        profile = self.w.profile()
        profile["education"] = [{"school_id": school, "institution": "College " + school, "transcript_id": "transcript-" + school}
                                for school in schools]
        self.w.save_profile(profile)

    def saved_run(self, run):
        """The run record as the upload hook reads it from the database."""
        return self.w.store.get("application_run", run["id"])

    def test_only_staged_copies_replace_colons_and_refresh_reports_the_same_names(self):
        """A site's upload filename can differ from the saved file name without changing the PDF."""
        job = self.jobs[0]
        letter = saved_letter(self.w.docs, job)
        self.w.store.job(job, cover_id=letter["id"], cover_state="generated")
        files = {"resume": (self.resume, "Resume:2e.pdf", "Resume-2e.pdf"),
                 "cover_letter": (letter, "Jane:Smith Cover Letter.pdf", "Jane-Smith Cover Letter.pdf")}
        for record, original, _ in files.values():
            self.w.docs._save({**record, "filename": original})
        run = self.start()
        brief = self.begin(run, job)
        updated = self.call("refresh_job", {"run_id": run["id"], "job_id": job})
        for kind, (record, original, expected) in files.items():
            path = Path(brief[kind]["path"])
            self.assertEqual((path.name, brief[kind]["filename"], updated[kind]["filename"]), (expected,) * 3)
            self.assertEqual(updated[kind]["path"], str(path))
            self.assertEqual(self.w.docs.get(record["id"])["filename"], original)
            self.assertEqual(path.read_bytes(), self.w.docs.asset(record["pdf_path"]).read_bytes())

    def test_staged_files_are_in_the_saved_run_before_the_reply_and_gone_when_the_job_ends(self):
        self.link_transcripts("first", "second", "third")
        run, seen = self.start(), []
        build = self.w.agent.runs.jobs._brief

        def reply(run, *rest):
            """The reply is built last; by then the hook must already find every path in the saved run."""
            seen.append(self.saved_run(run)["in_progress"][self.jobs[0]].get("upload_hashes"))
            return build(run, *rest)
        with patch.object(self.w.agent.runs.jobs, "_brief", side_effect=reply):
            brief = self.begin(run, self.jobs[0])
        resume, transcripts = brief["resume"], brief["transcripts"]
        hashes = {item["path"]: item["sha256"] for item in (resume, *transcripts)}
        self.assertEqual((seen, self.saved_run(run)["in_progress"][self.jobs[0]]["upload_hashes"]), ([hashes], hashes))
        self.assertEqual(len(hashes), 4)
        for path, digest in hashes.items():
            copy = Path(path)
            self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), digest)
            self.assertEqual((copy.resolve(), copy.parent.parent, copy.stat().st_mode & 0o777),
                             (copy, self.w.staging.root / self.jobs[0], 0o400))
        self.assertEqual(set(resume), {"document_id", "filename", "category", "path", "sha256"})
        self.assertEqual((Path(resume["path"]).name, resume["filename"]), ("resume.pdf", "resume.pdf"))
        self.assertEqual([set(item) for item in transcripts], [{"document_id", "school_id", "institution", "filename", "path", "sha256"}] * 3)
        self.assertEqual([(item["school_id"], item["filename"], Path(item["path"]).name) for item in transcripts],
                         [("first", "transcript-first.pdf", "Transcript.pdf"), ("second", "transcript-second.pdf", "Transcript.pdf"),
                          ("third", "transcript-third.pdf", "Transcript.pdf")])
        self.finish(run, self.jobs[0])
        self.assertEqual(([path for path in hashes if Path(path).exists()], self.saved_run(run)["in_progress"]), ([], {}))
        self.assertFalse(self.w.staging.root.exists())

    def test_legacy_transcript_link_survives_but_neither_original_nor_preview_is_staged(self):
        """Keep the existing school link without giving agents access to the non-PDF original."""
        self.link_transcripts("old")
        record = legacy_upload(self.w.docs, "transcript-old")
        profile = self.w.save_profile(self.w.profile())
        self.assertEqual(profile["education"][0]["transcript_id"], record["id"])
        profile["education"][0]["school_id"] = "new"
        with self.assertRaisesRegex(ValueError, "Choose a saved transcript"):
            self.w.save_profile(profile)
        self.assertNotIn(record["id"], [item["id"] for item in self.call("workspace_overview")["documents"]])
        with self.assertRaisesRegex(ValueError, "Replace this file with a PDF"):
            self.call("read_document", {"document_id": record["id"]})
        self.assertEqual(self.begin(self.start(), self.jobs[0])["transcripts"], [])
        self.assertEqual((self.w.docs.root / record["source_path"]).read_bytes(), b"legacy source")

    def test_existing_letter_stages_only_its_verified_pdf_even_when_the_editable_file_is_gone(self):
        """Prior generated letters keep working without any conversion or sidecar files."""
        job = self.jobs[0]
        record = saved_letter(self.w.docs, job)
        self.w.store.job(job, cover_id=record["id"], cover_state="generated")
        letter = self.begin(self.start(), job)["cover_letter"]
        path = Path(letter["path"])
        self.assertEqual((path.name, path.read_bytes()), ("Letter.pdf", self.w.docs.asset(record["pdf_path"]).read_bytes()))
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_the_stored_originals_are_never_handed_to_the_agent(self):
        self.link_transcripts("first")
        brief = self.begin(self.start(), self.jobs[0])
        for item in (brief["resume"], *brief["transcripts"]):
            self.assertFalse(Path(item["path"]).is_relative_to(self.w.docs.root))
            self.assertEqual(Path(item["path"]).read_bytes(), self.w.docs.original_bytes(item["document_id"]))

    def test_only_intact_transcripts_linked_to_a_school_are_staged_and_none_blocks_the_job(self):
        self.link_transcripts("first", "second", "third")
        self.document("unlinked", "transcript")
        (self.w.docs.root / "transcript-second/original.pdf").write_bytes(b"changed")
        shutil.rmtree(self.w.docs.root / "transcript-third")
        brief = self.begin(self.start(), self.jobs[0])
        self.assertEqual([item["school_id"] for item in brief["transcripts"]], ["first"])
        self.assertEqual(sorted(path.name for path in (self.w.staging.root / self.jobs[0]).iterdir()), ["resume", "transcript-first"])

    def test_a_refused_or_failed_begin_leaves_nothing_staged(self):
        run = self.start()
        with self.assertRaisesRegex(ValueError, "when the run started"):
            self.begin(run, self.jobs[0], resume_id="missing")
        self.assertFalse(self.w.staging.root.exists())
        with patch.object(self.w.store, "begin_preparation", side_effect=OSError("Database write failed")):
            with self.assertRaisesRegex(OSError, "Database write failed"):
                self.begin(run, self.jobs[0])
        self.assertFalse(self.w.staging.root.exists())
        live = self.w.agent.runs.open_run()
        self.assertEqual(live["in_progress"], {})
        self.assertTrue(Path(self.begin(run, self.jobs[0])["resume"]["path"]).is_file())

    def test_each_job_starts_from_an_empty_folder(self):
        self.link_transcripts("first")
        run = self.start()
        self.begin(run, self.jobs[0])
        self.finish(run, self.jobs[0])
        profile = self.w.profile()
        profile["education"] = []
        self.w.save_profile(profile)
        brief = self.begin(run, self.jobs[1])
        self.assertEqual(list(self.saved_run(run)["in_progress"][self.jobs[1]]["upload_hashes"]), [brief["resume"]["path"]])
        self.assertEqual([path.name for path in self.w.staging.root.iterdir()], [self.jobs[1]])
        self.assertEqual([path.name for path in (self.w.staging.root / self.jobs[1]).iterdir()], ["resume"])

    def test_ending_the_run_mid_job_clears_the_staged_files(self):
        run = self.start()
        path = Path(self.begin(run, self.jobs[0])["resume"]["path"])
        self.call("end_application_run", {"run_id": run["id"]})
        self.assertEqual((path.exists(), self.saved_run(run)["in_progress"]), (False, {}))

    def test_a_restart_clears_copies_a_crash_left_behind(self):
        run = self.start()
        path = Path(self.begin(run, self.jobs[0])["resume"]["path"])
        stray = self.w.staging.root / "earlier/Resume.pdf"
        stray.parent.mkdir()
        stray.write_bytes(b"left by a crash")
        HubRuns(self.w.agent)  # What ApplyDesk builds at startup; nothing told the earlier launch to stop.
        saved = self.saved_run(run)
        self.assertEqual((path.exists(), stray.exists(), saved["in_progress"], saved["status"]), (False, False, {}, "interrupted"))

    def test_closing_the_service_clears_the_staged_files_and_the_runs_list_of_them(self):
        run = self.start()
        path = Path(self.begin(run, self.jobs[0])["resume"]["path"])
        self.w.agent.close()
        saved = self.saved_run(run)
        self.assertEqual((path.exists(), "upload_hashes" in saved["in_progress"][self.jobs[0]]), (False, False))
        self.assertEqual((saved["status"], list(saved["in_progress"])), ("running", [self.jobs[0]]))  # The next launch interrupts it.
