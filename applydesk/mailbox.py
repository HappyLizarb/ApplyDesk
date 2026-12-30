"""A read-only connection to the user's Gmail, used only to read the mail that arrives during a job in progress."""

import hmac
import sqlite3
import threading
import time
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from . import google_login
from .agent_contract import object_fields
from .mail_verification import LEFT_OUT, bounded_text, decode_message, envelope, shown_mail
from .storage import now

SECRET = "google-mailbox"  # The name, in the secret store, of the token that renews the Google sign-in.
LOOKUP_TIME = 30  # Seconds after which a lookup starts no new step, so the agent's call ends before its own time limit.
READING_TIME = 15  # Seconds after that in which the messages Gmail handed over are read. A hostile one must not use them all.
SIGN_IN_TIME = 600  # Seconds a sign-in window has to come back from Google.
EARLY = 60  # Seconds before a reading token runs out at which it is replaced.
MAIL_LIFETIME = timedelta(minutes=10)  # However long a job has been in progress, no older mail is ever read.
NEWEST = 20  # Messages listed, newest first.
MAX_MESSAGE = 200_000  # Bytes read of one message.
LARGEST = 1_400_000  # Bytes of a message that Gmail's answer can still hold. A larger one is listed without being asked for.
# Every folder that mail arrives in, Spam included. Gmail lists Spam only when asked, and then Trash too.
FOLDERS = "-in:trash -in:sent -in:drafts -in:chats"
# Asks for none of a message's text: when it arrived, where it was filed, who sent it and its subject.
ARRIVAL = (("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"),
           ("fields", "internalDate,labelIds,sizeEstimate,payload/headers"))
WHOLE = {"format": "raw", "fields": "raw"}
# What the agent is told when the mail cannot be read. The user then finishes the step that asked for an email.
TOO_SLOW = "The mail server is too slow. Try again later, or ask the user to complete this step on the site."
NOT_OPENED = "The mail server did not open the user's inbox. Try again later, or ask the user to complete this step on the site."
UNREACHABLE = "The mail server could not be reached. Try again later, or ask the user to complete this step on the site."
NOT_CONNECTED = "No mailbox is connected in Profile. Ask the user to complete this step on the site."
CHANGED = "The user changed the email connection. Ask them to complete this step on the site."
EXPIRED = ("The user's Google sign-in has expired. Ask the user to click Connect in Profile again and to complete this "
           "step on the site.")
UNFINISHED = "Google did not complete the sign-in. Close this window and click Connect again."
NOT_SAVED = ("ApplyDesk could not save the sign-in on this Mac. Check that its data folder can be written and has room, "
             "then close this window and click Connect again.")


class _Refused(Exception):
    """Google no longer accepts the saved sign-in, so reading has to wait for a new one."""


class _Late(ValueError):
    """Gmail took too long over one request, or the lookup's time ran out. What was read until then is still handed over."""


class Mailbox:
    """One Gmail mailbox, read with Google's permission to read only; nothing read from it is saved on this Mac."""

    def __init__(self, workspace):
        self.w = workspace
        self.http = google_login.call
        self.lock = threading.Lock()  # Guards the saved mailbox, its token and the sign-in under way; never held during network calls.
        self.changes = 0
        self.pending = None  # The one sign-in whose answer from Google is still accepted.
        self.access = None  # (saved token, reading token made with it, when to replace that); never saved.
        self.renewals = 0  # Reading tokens Google has given for the saved sign-in.

    @property
    def expired(self):
        """Whether Google refused the saved sign-in. Kept beside the mailbox's record, which a lookup compares before and after."""
        return bool(self.w.store.get("mailbox_expired", "main"))

    @expired.setter
    def expired(self, refused):
        if not refused:
            self.w.store.delete("mailbox_expired", "main")
        elif not self.expired:
            self.w.store.put("mailbox_expired", "main", {"since": now()})

    def status(self):
        """What the Profile page shows; it asks every few seconds, so no token or client secret is read for it."""
        record = self._record()
        return {"connected": bool(record), "address": record["address"] if record else "",
                "google_ready": bool(google_login.client_id(self.w)), "expired": self.expired}

    def _record(self):
        """The mailbox a Google sign-in saved, or None."""
        return self.w.store.get("mailbox", "main")

    def save_client(self, data):
        """Keep the Google OAuth client the user chose; a sign-in begun with another client can no longer finish."""
        object_fields(data, ["client"])
        client = google_login.checked_client(data["client"])
        with self.lock:
            self.changes += 1
            self.pending = None
            google_login.save_client(self.w, *client)
        return {"ready": True}

    def google_start(self, redirect_uri, login_hint=""):
        """Begin a sign-in and return Google's consent address; only the newest one begun can be finished."""
        client = google_login.client_id(self.w)
        if not client:
            raise ValueError("Add your Google OAuth client in Profile before you connect your email.")
        address, state, verifier = google_login.consent_address(client, redirect_uri, login_hint)
        with self.lock:
            self.changes += 1
            self.pending = {"state": state, "verifier": verifier, "redirect_uri": redirect_uri,
                            "created": time.monotonic(), "change": self.changes}
        return address

    def google_finish(self, query):
        """Finish the sign-in that Google's redirect names: the page text and whether its window may close, or None for any other request."""
        state = (query.get("state") or [""])[0].encode(errors="replace")
        with self.lock:
            pending = self.pending
            if not pending or not hmac.compare_digest(state, pending["state"].encode()):
                return None
            self.pending = None  # Single use, whatever Google answered.
        if time.monotonic() - pending["created"] > SIGN_IN_TIME:
            return None
        if "error" in query:  # As when the user chose Cancel. Google's own words are never shown.
            return "Sign-in was cancelled. You can close this window.", True
        try:
            failure = self._connect(pending, (query.get("code") or [""])[0])
        except OSError:
            failure = "Google could not be reached. Check your internet connection, then close this window and click Connect again."
        except RuntimeError as problem:  # The secret store could not be read or written; its message says what to restore.
            failure = str(problem)
        return (failure, False) if failure else ("Your email is connected. You can close this window.", True)

    def _connect(self, pending, code):
        """Trade Google's one-time code for a lasting token, learn whose inbox it opens and save both; returns what went wrong, if anything."""
        client = google_login.client(self.w)
        if not client or not code:
            return UNFINISHED
        form = {"client_id": client[0], "client_secret": client[1], "code": code, "code_verifier": pending["verifier"],
                "grant_type": "authorization_code", "redirect_uri": pending["redirect_uri"]}
        status, reply = self.http(google_login.TOKEN, form=form)
        token, access = reply.get("refresh_token"), reply.get("access_token")
        if status != 200 or not bounded_text(token) or not bounded_text(access):
            return UNFINISHED
        status, reply = self.http(google_login.GMAIL + "/profile?fields=emailAddress", bearer=access)
        address = reply.get("emailAddress")
        if status != 200 or not bounded_text(address, 500):
            return ("Google did not let ApplyDesk read this mailbox. Check that the Gmail API is enabled for your OAuth "
                    "client, then close this window and click Connect again.")
        with self.lock:
            if self.changes != pending["change"]:
                return "The email connection was changed again in the meantime, so this sign-in was not saved."
            earlier = None
            with suppress(RuntimeError):  # A saved token that cannot be read any more is simply replaced.
                earlier = self.w.secrets.get(SECRET)
            try:
                self.w.secrets.set(SECRET, token)
                self.expired, self.access = False, None
                self.w.store.put("mailbox", "main", {"address": address, "connected_at": now()})  # Last, so that no mailbox is named without its token.
                return None
            except (OSError, sqlite3.Error):  # As when the data folder is read-only or the disk is full.
                with suppress(OSError, RuntimeError):  # A token that is about to be withdrawn takes no other's place.
                    self.w.secrets.set(SECRET, earlier) if earlier else self.w.secrets.delete(SECRET)
        # Nothing here can use what Google just granted, so Google is asked to withdraw it.
        threading.Thread(target=self._revoke, args=(token,), daemon=True).start()
        return NOT_SAVED

    def disconnect(self, data):
        """Forget the mailbox and its token at once, then ask Google to withdraw the permission as well."""
        object_fields(data, [])
        with self.lock:
            self.changes += 1
            self.pending, self.expired, self.access = None, False, None
            signed_in = self._record()
            self.w.store.delete("mailbox", "main")  # First, so the mailbox is off even if the secret file is damaged.
            token = self.w.secrets.get(SECRET) if signed_in else None
            self.w.secrets.delete(SECRET)
        if token:
            threading.Thread(target=self._revoke, args=(token,), daemon=True).start()
        return {"connected": False}

    def _revoke(self, token):
        """Best effort: the token is already forgotten here, and the user can also remove ApplyDesk in their Google account."""
        try:
            self.http(google_login.REVOCATION, form={"token": token})
        except Exception:
            pass

    def recent_mail(self, since):
        """The mail that arrived since then, at most ten minutes back, newest first, as the agent reads it.

        Every sender and every folder that mail arrives in is listed, because the agent, not ApplyDesk, now decides
        which message belongs to the step in front of it. No older message is ever asked for in full or returned.
        """
        deadline = time.monotonic() + LOOKUP_TIME
        with self._lookup() as saved:
            oldest = max(since, datetime.now(timezone.utc) - MAIL_LIFETIME)
            arrived, more = self._arrived(saved, oldest, deadline)
        return shown_mail(arrived, oldest, more, time.monotonic() + READING_TIME)

    @contextmanager
    def _lookup(self):
        """Do not release a lookup result if the user changed mailboxes during a Gmail request."""
        with self.lock:
            record = self._record()
            if not record:
                raise ValueError(NOT_CONNECTED)
            token = self.w.secrets.get(SECRET)
            if not token:
                self.expired = True  # The saved sign-in is gone, as when the secret file was restored from before it.
                raise ValueError(EXPIRED)
            renewals, generation = self.renewals, self.changes
        refused = False
        try:
            yield token
        except _Refused:
            refused = True
        finally:
            with self.lock:
                changed = self.changes != generation or self._record() != record
                if changed:
                    self.access = None  # A lookup that outlives a disconnect leaves no token behind.
                elif refused or self.renewals != renewals:
                    self.expired = refused  # Google's newest answer to the saved sign-in decides.
        if changed:
            raise ValueError(CHANGED)
        if refused:
            raise ValueError(EXPIRED)

    def _arrived(self, saved, oldest, deadline):
        """Gmail's record and content of each message that arrived since oldest, and whether more arrived than are listed.

        Gmail is asked for a message's content only once its own arrival time and labels place it in the window and
        outside Trash, Sent, Drafts and Chats. A message that Gmail gives no details of is still counted. One slow
        request costs only its own message. When the lookup's time runs out part of the way, the newest messages
        are returned and the rest count as not listed.
        """
        reading = {"saved": saved, "token": self._reading_token(saved, deadline), "renewed": False}  # One reading token a lookup.
        # Google's search counts in whole seconds, so it starts a little early; each message's own time decides below.
        search = {"includeSpamTrash": "true", "maxResults": NEWEST, "q": f"after:{int(oldest.timestamp()) - 1} {FOLDERS}",
                  "fields": "messages/id,nextPageToken"}
        reply = self._read(reading, deadline, "/messages", search)
        listed = reply.get("messages", []) if reply is not None else None
        if not isinstance(listed, list) or not all(isinstance(item, dict) and bounded_text(item.get("id"), 100) for item in listed):
            raise ValueError(NOT_OPENED)  # An answer that cannot be read is never taken for an empty mailbox.
        newest, arrived, slow, cut = listed[:NEWEST], [], False, False
        for index, item in enumerate(newest):
            path, found = "/messages/" + quote(item["id"], safe=""), None
            try:
                details = self._read(reading, deadline, path, ARRIVAL)
                if details is None:
                    continue  # Deleted since it was listed.
                found = envelope(details)
                if not found:
                    arrived.append((None, None))
                elif found[0] >= oldest and not found[1] & LEFT_OUT:
                    size = details.get("sizeEstimate")
                    fits = not isinstance(size, int) or size <= LARGEST
                    whole = self._read(reading, deadline, path, WHOLE) if fits else None
                    arrived.append((found, decode_message((whole or {}).get("raw"), MAX_MESSAGE)))
            except _Late:
                slow = True
                arrived.append((found, None))  # Listed with what is known of it, which may be nothing.
                if time.monotonic() >= deadline:
                    cut = index + 1 < len(newest)  # The newest messages were read; the agent is told that there are more.
                    break
        if slow and not any(content for _, content in arrived):
            raise _Late(TOO_SLOW)  # Nothing was read, and that must not look like an empty mailbox.
        return arrived, cut or len(listed) > NEWEST or bool(reply.get("nextPageToken"))

    def _reading_token(self, saved, deadline):
        """A short-lived token for reading, kept until shortly before it runs out and then made again with the saved one."""
        held = self.access
        if held and held[0] == saved and time.time() < held[2]:  # The wall clock: a token also ages while the Mac sleeps.
            return held[1]
        client = google_login.client(self.w)
        if not client:
            raise _Refused
        form = {"client_id": client[0], "client_secret": client[1], "refresh_token": saved, "grant_type": "refresh_token"}
        status, reply = self._ask(deadline, google_login.TOKEN, form=form)
        token, lifetime = reply.get("access_token"), reply.get("expires_in")
        # A refusal that names its reason is Google's final word on this sign-in or its client: expired, revoked, the client
        # deleted or disabled, an administrator's rule. A busy or failing server answers with another status.
        if status in (400, 401) and bounded_text(reply.get("error"), 200):
            raise _Refused
        if status != 200 or not bounded_text(token):
            raise ValueError(NOT_OPENED)
        self.access = (saved, token, time.time() + (min(lifetime, 3600) if type(lifetime) is int else 0) - EARLY)
        self.renewals += 1
        return token

    def _read(self, reading, deadline, path, query):
        """Read one Gmail response; None for a message that has vanished."""
        url = f"{google_login.GMAIL}{path}?{urlencode(query)}"
        status, reply = self._ask(deadline, url, bearer=reading["token"])
        if status == 401 and not reading["renewed"]:
            # Google stopped taking this reading token before its time, as after a long sleep: one new token is made and tried.
            self.access = None
            reading.update(token=self._reading_token(reading["saved"], deadline), renewed=True)
            status, reply = self._ask(deadline, url, bearer=reading["token"])
        if status == 404:
            return None
        if status != 200:
            self.access = None  # A reading token that Google turned down is not offered again.
            raise ValueError(NOT_OPENED)
        return reply

    def _ask(self, deadline, url, **details):
        """One call to Google within what is left of the lookup's time."""
        left = deadline - time.monotonic()
        if left <= 0:
            raise _Late(TOO_SLOW)
        try:
            return self.http(url, timeout=min(google_login.TIMEOUT, left), **details)
        except TimeoutError:
            raise _Late(TOO_SLOW) from None
        except OSError:
            raise ValueError(UNREACHABLE) from None
