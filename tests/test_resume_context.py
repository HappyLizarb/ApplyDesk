"""Uploaded resumes stay verified evidence that the agent reads by ID."""

import copy
import hashlib
import uuid

from workspace_fixture import WorkspaceFixture
from applydesk.document_deletion import DocumentDeletion
from applydesk.tool_catalog import agent_tool_schemas


class ReadDocumentTests(WorkspaceFixture):
    def call(self, name, data):
        """Call a tool exactly as the HTTP endpoint does, from a fresh agent connection."""
        return self.w.agent.call(uuid.uuid4().hex, name, data)

    def read_document(self, identity):
        """Read an upload through the same manifest-ID tool the agent uses."""
        return self.call("read_document", {"document_id": identity})

    def test_read_document_returns_verified_content_without_rewriting_file(self):
        """The agent can inspect an existing upload through the advertised strict tool."""
        source = self.w.docs.asset(self.resume["source_path"])
        before = source.read_bytes()
        original = copy.deepcopy(self.w.docs.manifest)
        result = self.read_document("resume")
        self.assertEqual((result["text"], result["blocks"]), (self.resume["text"], self.resume["blocks"]))
        self.assertEqual(result["source_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(self.w.docs.manifest, original)
        schema = next(tool["input_schema"] for tool in agent_tool_schemas() if tool["name"] == "read_document")
        self.assertEqual((schema["required"], schema["additionalProperties"]), (["document_id"], False))

    def test_read_document_rejects_unknown_ids_and_arbitrary_paths(self):
        """Document reading stays inside the workspace manifest and never opens raw paths."""
        for identity in ("missing", "../workspace.sqlite", "/etc/passwd", self.resume["source_path"]):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                self.read_document(identity)
        self.assertEqual(self.read_document("resume")["id"], "resume")

    def test_read_document_refuses_changed_bytes(self):
        """Changed bytes are a file problem, never content to read as evidence."""
        self.w.docs.asset(self.resume["source_path"]).write_bytes(b"different PDF bytes")
        with self.assertRaises(ValueError):
            self.read_document("resume")

    def test_deleted_upload_is_excluded_and_no_longer_downloadable(self):
        """Deletion cannot offer a historical attachment as a new resume choice."""
        self.w.store.job(self.job["id"], resume_id="resume")
        DocumentDeletion(self.w).delete({"document_id": "resume"})
        self.assertEqual(self.w.resumes.list(), [])
        self.assertNotIn("resume", [doc["id"] for doc in self.call("workspace_overview", {})["documents"]])
        self.assertFalse((self.w.docs.root / "resume").exists())
        self.assertIsNone(self.w.store.get("job", self.job["id"])["resume_id"])
        with self.assertRaises(ValueError):
            self.read_document("resume")
