"""Keep saved passwords in ApplyDesk's own data folder, so using them never needs a Keychain prompt."""

import json
import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

UNREADABLE = "ApplyDesk could not read its saved passwords. Restore passwords.json and passwords.key together."


class LocalSecrets:
    """Encrypt passwords in one file with a key beside it; both are readable only by this Mac user.

    The key sits next to the file, so this hides passwords from casual viewing, not from other programs
    running as the same user.
    """

    def __init__(self, root, keychain):
        self.path, self.key_path = Path(root) / "passwords.json", Path(root) / "passwords.key"
        self.keychain = keychain  # Passwords saved by earlier versions stay there and are only read.
        self.lock = threading.RLock()

    def _load(self):
        """The encrypted entries; a damaged file stops the call instead of looking empty."""
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise RuntimeError(UNREADABLE) from None
        if not isinstance(entries, dict):
            raise RuntimeError(UNREADABLE)
        return entries

    def _cipher(self, entries):
        """Create the key with the first password; never replace a lost key while entries depend on it."""
        try:
            return Fernet(self.key_path.read_bytes())
        except FileNotFoundError:
            if entries:
                raise RuntimeError(UNREADABLE) from None
        except (OSError, ValueError):
            raise RuntimeError(UNREADABLE) from None
        key = Fernet.generate_key()
        _write_private(self.key_path, key)
        return Fernet(key)

    def get(self, account):
        """A password saved here, or one an earlier version left in Keychain."""
        with self.lock:
            entries = self._load()
            if account not in entries:
                return self.keychain.get(account)
            try:
                return self._cipher(entries).decrypt(entries[account].encode()).decode()
            except (AttributeError, InvalidToken):
                raise RuntimeError(UNREADABLE) from None

    def set(self, account, secret):
        """Save a new or changed password here; an older Keychain copy is no longer used."""
        if not secret:
            raise ValueError("Enter a password to save.")
        with self.lock:
            entries = self._load()
            entries[account] = self._cipher(entries).encrypt(secret.encode()).decode()
            _write_private(self.path, json.dumps(entries).encode())

    def delete(self, account):
        """Forget a password saved here."""
        with self.lock:
            entries = self._load()
            if entries.pop(account, None) is not None:
                _write_private(self.path, json.dumps(entries).encode())


def _write_private(path, data):
    """Replace the file in one step, so a crash leaves either the old or the new version."""
    draft = path.with_name(path.name + ".new")
    draft.unlink(missing_ok=True)
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(draft, path)
