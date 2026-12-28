"""Loopback-only HTTP interface with session, origin, size, and path checks."""

import hmac
import html
import json
import mimetypes
import secrets
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import PROGRAM_ROOT
from .document_deletion import DocumentDeletion
from .employer_accounts import EmployerAccounts
from .window_ticket import WindowTickets
from .writing_style import read_style, save_style

WEB_ROOT = PROGRAM_ROOT / "web"
MAX_BODY = 29 * 1024 * 1024
AGENT_PREFIX, AGENT_MAX_BODY = "/api/agent/", 1024 * 1024  # The MCP helper's tool calls.
OUTDATED_SIGN_IN = "This sign-in is no longer valid. Close this window and click Connect in ApplyDesk again."


class AppServer(ThreadingHTTPServer):
    """One ephemeral port and session token per local app launch."""

    def __init__(self, workspace, port=0):
        self.workspace = workspace
        self.token = secrets.token_urlsafe(32)
        self.tickets = WindowTickets(self.token)
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.launch_url = self.origin + "/start?token=" + self.token


class Handler(BaseHTTPRequestHandler):
    """Serve only app assets and explicit actions; never expose arbitrary local files."""

    timeout = 30  # Seconds a silent connection may hold a thread.

    def version_string(self):
        """Do not tell callers which Python version runs here."""
        return "ApplyDesk"

    def log_message(self, *_):
        """URLs, document text, and user input do not belong in console logs."""

    def _headers(self, status, mime, size=0, extra=None):
        """Prevent cross-origin reads, framing, caching, and script injection."""
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; object-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _json(self, value, status=200):
        """Encode API responses without interpreting imported content as markup."""
        body = json.dumps(value).encode()
        self._headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _local(self):
        """Require the exact loopback Host header, so a renamed host cannot reach the app."""
        return self.headers.get("Host") == self.server.origin.removeprefix("http://")

    def _authorized(self):
        """Require the launch cookie and an exact loopback Host header."""
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
            token = cookies["applydesk"].value if "applydesk" in cookies else ""
        except Exception:
            return False
        return self._local() and self._token_matches(token)

    def _may_start(self, query):
        """Open a session for a one-time window ticket, the private launch token, or a window already signed in."""
        return self._local() and (self._authorized() or self._token_matches(query.get("token", [""])[0])
                                  or self.server.tickets.redeem(query.get("ticket", [""])[0]))

    def _token_matches(self, token):
        """Compare bytes, because compare_digest raises on non-ASCII text."""
        return hmac.compare_digest(token.encode(errors="replace"), self.server.token.encode())

    def do_GET(self):
        """All document previews and state requests share the same local session gate; only Google's answer to a sign-in passes without it."""
        parsed = urlparse(self.path)
        if parsed.path == "/start":
            if self._may_start(parse_qs(parsed.query)):
                self._headers(303, "text/plain", extra={"Location": "/", "Set-Cookie": f"applydesk={self.server.token}; HttpOnly; SameSite=Strict; Path=/"})
                return
        # Google's redirect arrives without the cookie, so the single-use state of the sign-in under way stands in for it.
        if parsed.path == "/oauth/google/callback" and self._local():
            result = self.server.workspace.mailbox.google_finish(parse_qs(parsed.query))
            # Any other answer changes nothing and learns nothing. It may be Google's to a sign-in the user began
            # too long ago or began again since, so it says what to do next.
            message, done = result or (OUTDATED_SIGN_IN, False)
            close = '<script src="/oauth-done.js"></script>' if done else ""  # A failure stays open to be read.
            body = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
                    '<title>ApplyDesk</title><script src="/theme.js"></script><link rel="stylesheet" href="/styles.css"></head>'
                    f'<body><div class="loading">{html.escape(message)}</div>{close}</body></html>').encode()
            self._headers(200 if result else 403, "text/html; charset=utf-8", len(body))
            self.wfile.write(body)
            return
        if not self._authorized():
            return self._json({"error": "Open ApplyDesk using its launcher."}, 403)
        try:
            self._get(parsed)
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, 400)

    def _get(self, parsed):
        """Map known read routes to data or contained asset paths."""
        query = parse_qs(parsed.query)
        if parsed.path == "/api/state":
            return self._json(self.server.workspace.state())
        if parsed.path == "/api/document":
            service = self.server.workspace.docs
            identity = query.get("id", [""])[0]
            return self._json(service.preview(identity) if query.get("preview") == ["1"] else service.get(identity))
        if parsed.path == "/api/writing-style":
            return self._json({"text": read_style(self.server.workspace)})
        if parsed.path == "/api/profile/export":
            return self._json(self.server.workspace.profile())
        if parsed.path == "/oauth/google/start":
            # Google answers to this launch's own port; the profile's email only saves the user from typing it there.
            address = self.server.workspace.mailbox.google_start(self.server.origin + "/oauth/google/callback",
                                                                 self.server.workspace.profile()["identity"]["email"])
            return self._headers(302, "text/plain", extra={"Location": address})
        if parsed.path.startswith("/asset/"):
            return self._file(*self.server.workspace.docs.asset_bytes(unquote(parsed.path[7:])))
        relative = "index.html" if parsed.path == "/" else unquote(parsed.path).lstrip("/")
        candidate = (WEB_ROOT / relative).resolve()
        if not candidate.is_relative_to(WEB_ROOT) or not candidate.is_file():
            return self._json({"error": "Not found."}, 404)
        self._file(candidate.name, candidate.read_bytes())

    def _file(self, filename, body):
        """Send the exact bytes already read from an authorized local asset."""
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self._headers(200, mime, len(body))
        self.wfile.write(body)

    def _body(self, limit, shape="Expected a JSON object."):
        """Read one bounded JSON object."""
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= limit or self.headers.get("Content-Type") != "application/json":
            raise ValueError("Expected a bounded JSON request.")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError(shape)
        return data

    def do_POST(self):
        """Reject cross-site writes even if a browser happens to retain the cookie."""
        path, w = urlparse(self.path).path, self.server.workspace
        if path.startswith(AGENT_PREFIX):
            return self._json(*self._agent(path.removeprefix(AGENT_PREFIX)))
        if not self._authorized() or self.headers.get("Origin") != self.server.origin or self.headers.get("X-ApplyDesk") != "1":
            return self._json({"error": "Invalid local app session or request origin."}, 403)
        # These take their own locks, so they run without the workspace lock.
        unlocked = {"/api/document/delete": DocumentDeletion(w).delete, "/api/jobs/remove": w.remove_jobs,
                    "/api/mailbox/google/client": w.mailbox.save_client, "/api/mailbox/disconnect": w.mailbox.disconnect,
                    "/api/job/status": w.store.set_board_status}
        try:
            data = self._body(MAX_BODY)
            if path in unlocked:
                return self._json(unlocked[path](data))
            if path != "/api/shutdown" and w.task_running():
                raise ValueError("A task is running. Wait before changing the workspace.")
            with w.lock:
                self._json(self._post(path, data))
        except (ValueError, KeyError, TypeError, RuntimeError) as exc:
            self._json({"error": str(exc)}, 400)
        except Exception:
            self._json({"error": "The action failed. Your saved workspace is retained."}, 500)

    def _agent(self, tool):
        """Return (body, status) for one MCP helper call; errors never echo credentials.

        The helper sends the launch token as a bearer credential, with the exact loopback Host and no browser Origin.
        """
        header = self.headers.get("Authorization", "")
        if (not self._local() or self.headers.get("Origin") or not header.startswith("Bearer ")
                or not self._token_matches(header.removeprefix("Bearer "))):
            return {"error": "Invalid ApplyDesk helper credentials."}, 403
        try:
            data = self._body(AGENT_MAX_BODY, "Expected a JSON object of tool arguments.")
            session = self.headers.get("X-ApplyDesk-Session", "")
            return {"result": self.server.workspace.agent.call(session, tool, data)}, 200
        except PermissionError as exc:
            return {"error": str(exc)}, 403
        except InterruptedError as exc:
            return {"error": str(exc)}, 409
        except (ValueError, KeyError, TypeError, RuntimeError) as exc:
            return {"error": str(exc)[:1000]}, 400
        except Exception:
            return {"error": "The tool failed. Your saved workspace is retained."}, 500

    def _post(self, path, data):
        """Dispatch a small fixed API; file imports run as background tasks."""
        w, accounts = self.server.workspace, EmployerAccounts(self.server.workspace)
        routes = {"/api/profile": w.save_profile, "/api/job/add": w.add_job,
                  "/api/import": w.start_import,
                  "/api/resume/details": w.resumes.save_details,
                  "/api/job/account": accounts.save, "/api/account/password": accounts.reveal,
                  "/api/account/save": accounts.update,
                  "/api/writing-style": lambda data: save_style(w, data), "/api/shutdown": self._shutdown}
        if path not in routes:
            raise ValueError("Unknown action.")
        return routes[path](data)

    def _shutdown(self, _):
        """End the open run as stopped by the user, then stop the server after this response has been returned."""
        self.server.workspace.agent.quit()
        threading.Thread(target=self.server.shutdown, daemon=True).start()
        return {"closed": True}
