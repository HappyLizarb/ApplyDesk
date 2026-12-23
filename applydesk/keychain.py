"""Read passwords that earlier versions saved in macOS Keychain, without putting secrets in command arguments."""

import ctypes as c
import sys


class Keychain:
    """Read generic passwords saved under the app's own service."""

    def __init__(self, service="local.applydesk"):
        if sys.platform != "darwin":
            raise RuntimeError("ApplyDesk requires macOS Keychain.")
        self.service = service.encode()
        self.sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
        self.cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.cf.CFRelease.argtypes = [c.c_void_p]
        self.sec.SecKeychainFindGenericPassword.argtypes = [c.c_void_p, c.c_uint32, c.c_char_p, c.c_uint32, c.c_char_p, c.POINTER(c.c_uint32), c.POINTER(c.c_void_p), c.POINTER(c.c_void_p)]
        self.sec.SecKeychainItemFreeContent.argtypes = [c.c_void_p, c.c_void_p]

    def _find(self, account):
        """Return a Keychain item and data pointer; caller must release both."""
        name = account.encode()
        length, data, item = c.c_uint32(), c.c_void_p(), c.c_void_p()
        status = self.sec.SecKeychainFindGenericPassword(None, len(self.service), self.service, len(name), name, c.byref(length), c.byref(data), c.byref(item))
        if status == 100002:
            raise RuntimeError("macOS could not find a Keychain resource (100002). Reopen ApplyDesk from your Mac login session and retry.")
        if status not in (0, -25300):
            raise RuntimeError(f"Keychain access failed ({status}). Check the login Keychain and any ApplyDesk access prompt.")
        return status, length.value, data, item

    def get(self, account):
        """Read a secret into memory without exposing it in the API response."""
        status, length, data, item = self._find(account)
        if status == -25300:
            return None
        try:
            return c.string_at(data, length).decode()
        finally:
            self.sec.SecKeychainItemFreeContent(None, data)
            self.cf.CFRelease(item)
