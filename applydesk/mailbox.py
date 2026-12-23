"""A read-only connection to the user's application email, used only to find a sign-in code for the job in progress."""

import email.errors
import imaplib
import ipaddress
import re
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr

from .agent_contract import object_fields
from .sign_in_mail import find_codes, for_employer, message_text, other_purpose, parsed, sender_domain, sent_by
from .storage import now

SERVERS = {"gmail": "imap.gmail.com", "icloud": "imap.mail.me.com", "fastmail": "imap.fastmail.com",
           "yahoo": "imap.mail.yahoo.com", "zoho": "imap.zoho.com"}
SECRET = "mailbox"  # The app password's name in the secret store.
PORT, TIMEOUT = 993, 10
LOOKUP_TIME = 30  # Seconds after which a lookup starts no new step, so the agent's call ends before its own time limit.
CODE_LIFETIME = timedelta(minutes=10)
NEWEST = 20  # Messages checked, newest first.
MAX_MESSAGE = 200_000  # Bytes read of one message.
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class Mailbox:
    """One mailbox, opened read-only for each lookup; its messages never leave this module."""

    def __init__(self, workspace, client=None):
        self.w = workspace
        self.client = client or _client
        self.lock = threading.Lock()  # Guards the saved mailbox and its password as one pair; never held during network calls.
        self.changes = 0

    def status(self):
        """What the Profile page shows; the app password is never included."""
        record = self.w.store.get("mailbox", "main")
        return {"connected": bool(record), "address": record["address"] if record else ""}

    def connect(self, data):
        """Save the mailbox only after a read-only sign-in works."""
        object_fields(data, ["provider", "server", "address", "password"])
        if not all(isinstance(value, str) and len(value) <= 500 for value in data.values()):
            raise ValueError("Enter the mailbox details as text.")
        # Google shows app passwords in groups that can be copied with non-breaking spaces.
        address, password = data["address"].strip(), data["password"].replace("\u00a0", " ").strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address) or not password:
            raise ValueError("Enter your email address and its app password.")
        if not (address + password).isascii() or not (address + password).isprintable():
            raise ValueError("The address or app password has characters that mail servers do not accept. Copy it again.")
        server = SERVERS.get(data["provider"]) or mail_server(data["server"])
        with self.lock:
            self.changes += 1
            change = self.changes
        with self._open(server, address, password, time.monotonic() + LOOKUP_TIME):
            pass
        with self.lock:
            if self.changes != change:
                raise ValueError("The email connection was changed again in the meantime, so this sign-in was not saved.")
            self.w.secrets.set(SECRET, password)
            self.w.store.put("mailbox", "main", {"server": server, "address": address, "connected_at": now()})
        return {"connected": True}

    def disconnect(self, data):
        """Forget the mailbox and its app password."""
        object_fields(data, [])
        with self.lock:
            self.changes += 1
            self.w.store.delete("mailbox", "main")  # First, so the mailbox is off even if the secret file is damaged.
            self.w.secrets.delete(SECRET)
        return {"connected": False}

    def sign_in_code(self, company, site, since):
        """The newest sign-in code this employer's site sent after the given time, or a reason to ask the user."""
        with self.lock:
            record = self.w.store.get("mailbox", "main")
            password = self.w.secrets.get(SECRET) if record else None
        if not password:
            raise ValueError("No mailbox is connected in Profile. Ask the user for the code.")
        found = self._newest_code(record, password, company, site, since)
        with self.lock:
            if self.w.store.get("mailbox", "main") != record:
                raise ValueError("The user changed the email connection. Ask them for the code.")
        return found

    def _newest_code(self, record, password, company, site, since):
        oldest, deadline = max(since, datetime.now(timezone.utc) - CODE_LIFETIME), time.monotonic() + LOOKUP_TIME
        unplaced = False
        with self._open(record["server"], record["address"], password, deadline) as client:
            for received, sender, subject, body in _messages(client, oldest, site, deadline):
                codes = find_codes(f"{subject}\n{body}", company)
                if not codes:
                    continue
                if not for_employer(sender, subject, body, company, site):
                    unplaced = True
                    continue
                refusal = other_purpose(f"{subject}\n{body}", company)
                if refusal:
                    raise ValueError(f"The newest code from this site {refusal}. Ask the user to handle it.")
                if len(codes) != 1:
                    raise ValueError("The newest email does not show one clear code. Ask the user for it.")
                return {"code": codes[0], "sender": sender_domain(sender), "received_at": received.isoformat()}
        if unplaced:
            raise ValueError("This site emailed a code, but not clearly for this employer's careers sign-in. Ask the user for it.")
        raise ValueError("No sign-in code from this site has arrived in the last 10 minutes. Wait 20 seconds and try "
                         "again, at most three times. Then ask the user.")

    @contextmanager
    def _open(self, server, address, password, deadline):
        """Sign in and open the inbox with EXAMINE, which cannot change or mark any message."""
        client = None
        try:
            client = self.client(server)
            _require_time(deadline)
            try:
                client.login(address, password)
            except imaplib.IMAP4.error:
                raise ValueError("The mail server refused this sign-in. Use an app password from your email provider, "
                                 "not your normal password.") from None
            _require_time(deadline)
            if client.select("INBOX", readonly=True)[0] != "OK":
                raise ValueError("The mail server did not open your inbox.")
            yield client
        except (OSError, imaplib.IMAP4.error):
            raise ValueError("The mail server could not be reached. Check the server and your internet connection.") from None
        finally:
            if client is not None:
                try:
                    client.logout()
                except (OSError, imaplib.IMAP4.error):
                    pass


def _require_time(deadline):
    if time.monotonic() > deadline:
        raise ValueError("The mail server is too slow. Try again later, or ask the user for the code.")


def _client(server):
    """A verified TLS connection; a server the user typed must be public each time.

    The built-in names skip that check because some VPN and proxy apps answer every name with a placeholder address.
    """
    host = server if server in SERVERS.values() else mail_server(server)
    return imaplib.IMAP4_SSL(host, PORT, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)


def mail_server(value):
    """Accept only a public host name, never this Mac or its local network."""
    host = value.strip().lower()
    if not re.fullmatch(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        raise ValueError("Enter your provider's IMAP server name, such as imap.example.com.")
    try:
        addresses = socket.getaddrinfo(host, PORT, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError("The mail server could not be found. Check its name.") from None
    if any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("The mail server must be on the public internet.")
    return host


MALFORMED = (LookupError, ValueError, AttributeError, TypeError, RecursionError, email.errors.MessageError)  # From parsing.


def _messages(client, oldest, site, deadline):
    """This site's recent messages, newest first; other senders' messages are never read, and none is marked as read."""
    day = oldest - timedelta(days=1)  # Servers compare SINCE by their own local date.
    _require_time(deadline)
    status, data = client.uid("SEARCH", None, "SINCE", f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}")
    if status != "OK":
        raise ValueError("The mail server could not search your inbox.")
    for uid in reversed((data[0] or b"").split()[-NEWEST:]):
        _require_time(deadline)
        header = _fetch(client, uid, "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM)]<0.4000>)")
        arrived = header and imaplib.Internaldate2tuple(header[0])  # The server's own time, which a sender cannot set.
        if not arrived:
            continue
        received = datetime.fromtimestamp(time.mktime(arrived), timezone.utc)
        try:
            sender = parseaddr(str(parsed(header[1])["from"] or ""))[1]
        except MALFORMED:
            continue
        if received < oldest or not sent_by(sender, site):
            continue
        _require_time(deadline)
        body = _fetch(client, uid, f"(BODY.PEEK[]<0.{MAX_MESSAGE}>)")
        try:
            content = message_text(body[1]) if body else None
        except MALFORMED:  # One bad message cannot block the others.
            continue
        if content:
            yield received, sender, *content


def _fetch(client, uid, items):
    """One message's details, wherever the server puts them in its reply, and its content."""
    status, data = client.uid("FETCH", uid, items)
    parts = [part for part in data or [] if part] if status == "OK" else []
    content = next((part[1] for part in parts if isinstance(part, tuple)), None)
    details = b" ".join(part[0] if isinstance(part, tuple) else part for part in parts)
    return None if content is None else (details, content)
