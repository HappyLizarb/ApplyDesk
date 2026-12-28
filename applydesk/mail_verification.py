"""Read Gmail metadata before message bodies and require authenticated mail for browser actions."""

import base64
import email.errors
import re
from datetime import datetime, timezone
from email.parser import BytesHeaderParser
from email.utils import getaddresses
from urllib.parse import urlsplit

from .sign_in_links import MANUAL, choose_link, message_with_links
from .sign_in_mail import for_employer

MALFORMED = (LookupError, ValueError, AttributeError, TypeError, RecursionError, email.errors.MessageError)


class LinkUnavailable(ValueError):
    """A safe explanation for the agent, containing no email text or destination."""


def bounded_text(value, limit=4096):
    """Only accept nonempty Google response fields of a plausible size."""
    return isinstance(value, str) and 0 < len(value) <= limit


def message_sender(details):
    """Use Gmail's arrival time and a single sender before requesting message contents."""
    try:
        received = datetime.fromtimestamp(int(details["internalDate"]) / 1000, timezone.utc)
        headers = details["payload"]["headers"]
        address, = [item["value"] for item in headers if item["name"].lower() == "from"]
        (_, sender), = getaddresses([address])
        return received, sender
    except (*MALFORMED, ArithmeticError, OSError):
        return None


def decode_message(raw, limit):
    """Bound the decode and flag partial mail so a missing second button cannot hide ambiguity."""
    if not isinstance(raw, str) or not raw:
        return None
    prefix = raw[:((limit + 2) // 3) * 4]
    try:
        data = base64.b64decode(prefix + "=" * (-len(prefix) % 4), altchars=b"-_", validate=True)
    except ValueError:
        return None
    return data[:limit], len(data) > limit or len(raw) > len(prefix)


def _authenticated(content, sender, recipients):
    """Match one intended recipient and Gmail's DMARC verdict for the same sender as its metadata."""
    headers = BytesHeaderParser().parsebytes(content)
    address, = headers.get_all("From", [])
    (_, author), = getaddresses([address])
    (_, recipient), = getaddresses(headers.get_all("To", []))
    if author != sender or not recipient or recipient.casefold() not in recipients:
        return False
    results = headers.get_all("Authentication-Results", [])
    google = [str(value).lower().split(";") for value in results
              if str(value).split(";", 1)[0].strip().lower() == "mx.google.com"]
    if len(google) != 1:
        return False
    verdict, = [part.strip() for part in google[0][1:] if part.strip().startswith("dmarc=")]
    domain = sender.rpartition("@")[2].lower()
    return bool(re.fullmatch(r"dmarc=pass\s+(?:\([^()]*\)\s+)?header\.from=" + re.escape(domain), verdict))


def newest_link(messages, company, origin, purpose, recipients):
    """Select one fresh employer action, refusing ambiguous mail without falling back to older links."""
    site = urlsplit(origin).hostname
    for received, sender, content, truncated in messages:
        if truncated:
            raise LinkUnavailable(MANUAL)
        try:
            parsed = message_with_links(content)
            if not parsed:
                continue
            subject, body, candidates = parsed
            if not candidates or not for_employer(sender, subject, body, company, site):
                continue
            if not _authenticated(content, sender, recipients):
                raise ValueError
            link = choose_link(subject, body, candidates, origin, purpose)
        except MALFORMED:
            raise LinkUnavailable(MANUAL) from None
        if link:
            return received, link
    raise LinkUnavailable("No matching email link has arrived. Wait 20 seconds between checks, at most three attempts.")
