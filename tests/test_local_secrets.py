"""Employer passwords stay in private app files, and Keychain is only read for older accounts."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from applydesk.local_secrets import LocalSecrets
from applydesk.workspace import Workspace


class LocalSecretsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root, self.keychain = Path(temp.name), Mock()
        self.keychain.get.return_value = None
        self.secrets = LocalSecrets(self.root, self.keychain)

    def test_new_passwords_survive_a_restart_without_touching_keychain(self):
        self.secrets.set("employer-account:1", "synthetic-å-1")
        self.secrets.set("employer-account:2", "synthetic-2")
        reopened = LocalSecrets(self.root, self.keychain)
        self.assertEqual(reopened.get("employer-account:1"), "synthetic-å-1")
        self.assertEqual(reopened.get("employer-account:2"), "synthetic-2")
        self.assertEqual(self.keychain.mock_calls, [])

    def test_files_are_private_and_never_hold_the_plain_password(self):
        self.secrets.set("employer-account:1", "synthetic-plain")
        self.assertEqual({path.name for path in self.root.iterdir()}, {"passwords.json", "passwords.key"})
        for path in self.root.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"synthetic-plain", path.read_bytes())

    def test_older_accounts_are_read_from_keychain_and_a_reset_is_saved_here(self):
        self.keychain.get.return_value = "synthetic-old"
        self.assertEqual(self.secrets.get("employer-account:old"), "synthetic-old")
        self.assertFalse((self.root / "passwords.json").exists())
        self.secrets.set("employer-account:old", "synthetic-reset")
        self.assertEqual(self.secrets.get("employer-account:old"), "synthetic-reset")
        self.assertEqual({call[0] for call in self.keychain.mock_calls}, {"get"})  # Keychain is only ever read.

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
        with patch("applydesk.workspace.Keychain"):
            workspace = Workspace(self.root / "app")
        self.addCleanup(workspace.store.close)
        self.assertIsInstance(workspace.secrets, LocalSecrets)
