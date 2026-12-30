"""Synthetic workspaces: an empty one, and one with a confirmed profile, a general-purpose resume and a saved job."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from applydesk.workspace import Workspace
from test_employer_accounts import MemorySecrets


def stored_document(service, identity, kind):
    """Save known source and preview bytes as the in-app copy an upload leaves, without running a renderer."""
    directory = service.root / identity
    directory.mkdir()
    source, image = directory / "original.pdf", directory / "page.png"
    source.write_bytes(b"synthetic PDF source")
    image.write_bytes(b"synthetic PNG page")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    record = {"id": identity, "kind": kind, "filename": identity + ".pdf", "document_type": kind,
              "source_path": identity + "/original.pdf", "pdf_path": identity + "/original.pdf",
              "source_sha256": digest, "sha256": digest, "image_paths": [identity + "/page.png"], "text": "Alex Test"}
    return service._save(record)


def synthetic_pages(source, directory, *, page_count=None):
    """Stand in for the page renderer, which takes half a second a file, where a test is not about previews."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "page-1.png").write_bytes(b"synthetic PNG page")
    return [directory / "page-1.png"]


class EmptyWorkspace(unittest.TestCase):
    real_previews = True  # False where a class imports files and checks nothing about their page images.

    def setUp(self):
        """A private temporary workspace with nothing saved and in-memory secrets."""
        self.temp = tempfile.TemporaryDirectory()
        self.w = Workspace(Path(self.temp.name), secrets=MemorySecrets())
        if not self.real_previews:
            renderer = patch("applydesk.documents.render_pdf", synthetic_pages)
            renderer.start()
            self.addCleanup(renderer.stop)

    def tearDown(self):
        """Release the database before deleting the isolated fixture."""
        self.w.close()
        self.temp.cleanup()


class WorkspaceFixture(EmptyWorkspace):
    def setUp(self):
        """Use immutable synthetic files without accessing any saved personal workspace."""
        super().setUp()
        profile = self.w.profile()
        profile["identity"].update(legal_name="Alex Test", email="alex@example.test")
        profile.update(confirmed=True, skills=["Python"])
        profile["preferences"].update(disability="yes", veteran="decline")
        self.w.save_profile(profile)
        self.resume = self.document("resume", "resume")
        self.w.resumes.add("resume")
        self.job = self.w.store.add_job("https://example.test/jobs/one")
        self.w.store.job(self.job["id"], company="Example", title="Engineer", details="Required: Python.", details_origin="captured")

    def document(self, identity, kind):
        """Create known immutable source and preview bytes for version tests."""
        return stored_document(self.w.docs, identity, kind)
