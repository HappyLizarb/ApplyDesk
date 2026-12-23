"""One-time sign-in addresses for the app window.

Other programs can see the address in Chrome's command line, so it must not contain the session token.
"""

import hashlib
import hmac
import secrets
import time
from urllib.parse import parse_qs, urlsplit

LIFETIME = 120  # Seconds Chrome has to open its first page.


def _signature(token, issued, nonce):
    """Only a holder of the private session token can produce this."""
    return hmac.new(token.encode(), f"window:{issued}:{nonce}".encode(), hashlib.sha256).hexdigest()


def window_url(launch_url):
    """Turn the private launch address into one that opens a single window."""
    parts = urlsplit(launch_url)
    token = parse_qs(parts.query)["token"][0]
    issued, nonce = int(time.time()), secrets.token_hex(16)
    return f"{parts.scheme}://{parts.netloc}/start?ticket={issued}.{nonce}.{_signature(token, issued, nonce)}"


class WindowTickets:
    """Accept each fresh ticket once."""

    def __init__(self, token):
        self.token = token
        self.used = set()

    def redeem(self, ticket):
        """Check the signature and age, then make the ticket useless to anyone who saw it."""
        try:
            issued, nonce, signature = ticket.split(".")
            age = time.time() - int(issued)
        except ValueError:
            return False
        if not hmac.compare_digest(signature.encode(errors="replace"), _signature(self.token, issued, nonce).encode()):
            return False
        if not -5 <= age <= LIFETIME or nonce in self.used:
            return False
        self.used.add(nonce)
        return True
