"""Employer passwords stay in private app files."""

import tempfile
import unittest
from pathlib import Path

from applydesk.local_secrets import LocalSecrets
from applydesk.workspace import Workspace


class LocalSecretsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.secrets = LocalSecrets(self.root)

    def test_passwords_survive_a_restart_and_can_be_changed_or_forgotten(self):
        self.secrets.set("employer-account:1", "synthetic-å-1")
        self.secrets.set("employer-account:2", "synthetic-2")
        reopened = LocalSecrets(self.root)
        self.assertEqual(reopened.get("employer-account:1"), "synthetic-å-1")
        self.assertEqual(reopened.get("employer-account:2"), "synthetic-2")
        reopened.set("employer-account:2", "synthetic-reset")
        reopened.delete("employer-account:1")
        self.assertEqual((self.secrets.get("employer-account:1"), self.secrets.get("employer-account:2")), (None, "synthetic-reset"))
        self.assertIsNone(self.secrets.get("employer-account:never-saved"))

    def test_files_are_private_and_never_hold_the_plain_password(self):
        self.secrets.set("employer-account:1", "synthetic-plain")
        self.assertEqual({path.name for path in self.root.iterdir()}, {"passwords.json", "passwords.key"})
        for path in self.root.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"synthetic-plain", path.read_bytes())

    def test_a_lost_key_or_damaged_file_is_reported_and_never_overwritten(self):
        self.secrets.set("employer-account:1", "synthetic-1")
        saved = (self.root / "passwords.json").read_bytes()
        (self.root / "passwords.key").unlink()
        for call in (lambda: self.secrets.get("employer-account:1"), lambda: self.secrets.set("employer-account:2", "x")):
            with self.assertRaisesRegex(RuntimeError, "Restore"):
                call()
        self.assertEqual((self.root / "passwords.json").read_bytes(), saved)
        (self.root / "passwords.json").write_text("damaged")
        with self.assertRaisesRegex(RuntimeError, "Restore"):
            self.secrets.get("employer-account:1")

    def test_the_app_uses_this_store_by_default(self):
        workspace = Workspace(self.root / "app")
        self.addCleanup(workspace.store.close)
        self.assertIsInstance(workspace.secrets, LocalSecrets)
