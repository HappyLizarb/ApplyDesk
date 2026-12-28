"""Google sign-in for the mailbox: the user's OAuth client, the consent address, and every call ApplyDesk makes to Google."""

import base64
import hashlib
import http.client
import json
import re
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from .storage import now

# Google's addresses are fixed here; the ones that a client file names are never used.
AUTHORIZATION = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOCATION = "https://oauth2.googleapis.com/revoke"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"  # Google lets its holder read mail and nothing else.
SECRET = "google-client"  # The saved client secret's name in the secret store.
ID_SHAPE = re.compile(r"[0-9]{1,30}-[0-9A-Za-z]{1,100}\.apps\.googleusercontent\.com")
SECRET_SHAPE = re.compile(r"[!-~]{1,200}")  # Short, visible ASCII without spaces or line ends.
TIMEOUT = 10  # Seconds one call may take.
MAX_REPLY = 2_000_000  # Bytes read of one reply; a longer one counts as unreadable.


def checked_client(data):
    """The id and secret of a Desktop app client, from the file Google lets you download or as the plain pair."""
    if isinstance(data, dict) and "web" in data:
        raise ValueError("This file is for a web application. In Google Cloud, create an OAuth client of type Desktop app "
                         "and choose its file instead.")
    fields = data.get("installed", data) if isinstance(data, dict) else None
    identity, secret = (fields.get("client_id"), fields.get("client_secret")) if isinstance(fields, dict) else (None, None)
    valid_id = isinstance(identity, str) and ID_SHAPE.fullmatch(identity)
    if valid_id and secret in (None, ""):
        # Google puts the secret only into the file it offers at the moment the client is created.
        raise ValueError("This client file has no client secret. In Google Cloud, add a new secret to the client, or create "
                         "a new Desktop app client, and choose the file you download right then.")
    if not (valid_id and isinstance(secret, str) and SECRET_SHAPE.fullmatch(secret)):
        raise ValueError("This is not a Google OAuth client file. Choose the JSON file that Google Cloud offers for your "
                         "Desktop app client.")
    return identity, secret


def save_client(workspace, identity, secret):
    """Keep a checked client: its secret with the other secrets, its id in a record that says a client exists."""
    workspace.secrets.set(SECRET, secret)
    workspace.store.put("google_client", "main", {"client_id": identity, "saved_at": now()})


def client_id(workspace):
    """The id of the saved client, or "" without one; no secret store is opened, because the window asks every few seconds."""
    return (workspace.store.get("google_client", "main") or {}).get("client_id", "")


def client(workspace):
    """The saved client as (id, secret); None without one, or when its secret is no longer in the secret store."""
    identity = client_id(workspace)
    secret = workspace.secrets.get(SECRET) if identity else None
    return (identity, secret) if secret else None


def consent_address(identity, redirect_uri, login_hint=""):
    """Google's consent page for reading mail, as (address, state, verifier).

    The state shows that an answer belongs to this request. The verifier, of which Google sees only a hash here,
    lets nobody but the asker redeem the code that comes back.
    """
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    # Offline access with a fresh consent makes Google return a token that renews the sign-in.
    query = {"response_type": "code", "client_id": identity, "redirect_uri": redirect_uri, "scope": SCOPE, "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    if login_hint:
        query["login_hint"] = login_hint
    return AUTHORIZATION + "?" + urllib.parse.urlencode(query), state, verifier


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A token must not follow a redirect to another address, so a redirect is reported as a refusal."""

    def redirect_request(self, *_):
        return None


def call(url, form=None, bearer="", timeout=TIMEOUT):
    """One call to Google, a form sent or an address read: its status and the JSON object it answered with, {} for anything else.

    A token travels only in the form or the Authorization header, over verified HTTPS. A failed connection raises
    OSError, and one that takes too long TimeoutError, with no detail of the request.
    """
    if not url.startswith((TOKEN, REVOCATION, GMAIL + "/")):
        raise ValueError("ApplyDesk calls only Google's token and Gmail addresses.")
    body = None if form is None else urllib.parse.urlencode(form).encode()
    headers = {"User-Agent": "ApplyDesk", **({"Authorization": "Bearer " + bearer} if bearer else {})}  # Not the Python version.
    request = urllib.request.Request(url, body, headers)
    # Built for each call, so a proxy or VPN switched on later is used.
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    end = time.monotonic() + timeout
    try:
        try:
            reply = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as refusal:  # A refusal still says why, as JSON.
            reply = refusal
        with reply:
            status, content = reply.status, _content(reply, end)
    except TimeoutError:
        raise TimeoutError("Google answered too slowly.") from None
    except (OSError, http.client.HTTPException) as problem:
        late = isinstance(getattr(problem, "reason", None), TimeoutError)
        raise (TimeoutError("Google answered too slowly.") if late else OSError("Google could not be reached.")) from None
    try:
        value = json.loads(content)
    except (ValueError, RecursionError):
        value = None
    return status, value if isinstance(value, dict) else {}


def _content(reply, end):
    """The reply's bytes, or none of them when it is longer than any answer ApplyDesk needs."""
    parts, size = [], 0
    while chunk := reply.read1(65536):
        size += len(chunk)
        if time.monotonic() > end:
            raise TimeoutError
        if size > MAX_REPLY:
            return b""
        parts.append(chunk)
    return b"".join(parts)
