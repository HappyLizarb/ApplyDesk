"""Transcripts follow one explicit education entry, even for repeated school names."""

import base64
from unittest.mock import patch

from applydesk.document_deletion import DocumentDeletion
from applydesk.profile import model_profile
from applydesk.workspace import Workspace
from test_documents import sample_pdf
from workspace_fixture import WorkspaceFixture


class SchoolTranscriptTests(WorkspaceFixture):
    real_previews = False

    def test_upload_replace_delete_and_restart_are_scoped_to_one_entry(self):
        """A real PDF reaches both undergraduate majors and leaves the doctoral transcript alone."""
        profile = self.w.profile()
        profile["education"] = [{"school_id": school, "institution": "College", "field": field}
                                for school, field in (("first", "Art"), ("first", "Science"), ("later", "Physics"))]
        self.w.save_profile(profile)
        upload = {"filename": "Transcript.pdf", "kind": "transcript", "data": base64.b64encode(sample_pdf()).decode()}
        earlier = self.w.import_file({**upload, "school_id": "first"})["id"]
        later = self.w.import_file({**upload, "school_id": "later"})["id"]
        revised = self.w.import_file({**upload, "school_id": "first"})["id"]
        current = self.w.profile()
        self.assertTrue(current["confirmed"])
        self.assertEqual([r["transcript_id"] for r in model_profile(current)["education"]], [revised, revised, later])
        self.assertIn(earlier, self.w.docs.manifest)
        deletion = DocumentDeletion(self.w)
        with patch.object(self.w.docs, "remove_upload", side_effect=ValueError("busy")):
            with self.assertRaisesRegex(ValueError, "busy"):
                deletion.delete({"document_id": revised})
        self.assertEqual(self.w.profile(), current)
        deletion.delete({"document_id": revised})
        self.w.close()
        self.w = Workspace(self.temp.name, secrets=self.w.secrets)
        self.assertEqual([r["transcript_id"] for r in self.w.profile()["education"]], ["", "", later])
        self.assertIn(later, self.w.docs.manifest)
        self.assertNotIn(revised, self.w.docs.manifest)

    def test_unsaved_entry_and_invalid_links(self):
        """Draft files cannot overwrite saved schools or substitute a resume for a transcript."""
        previous = self.w.profile()
        upload = {"filename": "Draft.pdf", "kind": "transcript", "data": base64.b64encode(sample_pdf()).decode()}
        with self.assertRaisesRegex(ValueError, "saved school"):
            self.w.import_file({**upload, "school_id": "missing"})
        document = self.w.import_file({**upload, "school_id": ""})["id"]
        self.assertEqual(self.w.profile(), previous)
        row = {"school_id": "draft", "institution": "College", "transcript_id": document}
        for rows in [[{**row, "transcript_id": invalid}] for invalid in ("missing", self.resume["id"])]:
            with self.assertRaisesRegex(ValueError, "saved transcript"):
                self.w.save_profile({**previous, "education": rows})
        with self.assertRaisesRegex(ValueError, "separate transcript"):
            self.w.save_profile({**previous, "education": [row, {**row, "school_id": "other"}]})
        saved = self.w.save_profile({**previous, "education": [row]})
        self.assertEqual(saved["education"][0]["transcript_id"], document)
        self.assertEqual(self.w.save_profile({**saved, "education": []})["education"], [])
        self.assertIn(document, self.w.docs.manifest)
