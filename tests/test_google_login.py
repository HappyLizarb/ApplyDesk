"""Connecting the mailbox is a Google sign-in for reading only, and its answer counts once, on this Mac, for the newest request."""

import base64
import hashlib
import http.client
import http.server
import io
import json
import os
import sqlite3
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from applydesk import google_login
from applydesk.mailbox import SECRET, Mailbox
from agent_server_helpers import AgentServerFixture
from test_mailbox import (ACCESS, ADDRESS, CLIENT, CLIENT_ID, CLIENT_SECRET, CODE, CONNECTED, REDIRECT, REFRESH, SECRETS,
                          FakeGoogle, connect, sign_in)
from workspace_fixture import EmptyWorkspace

OTHER_ID, OTHER_SECRET = "987-other.apps.googleusercontent.com", "other-secret"
UNFINISHED = "Google did not complete the sign-in."


def asked(address):
    """What a consent address asks Google for, one value per name."""
    return {key: values[0] for key, values in parse_qs(urlsplit(address).query, strict_parsing=True).items()}


class ClientTests(EmptyWorkspace):
    def test_without_a_saved_client_there_is_none(self):
        self.assertEqual((google_login.client_id(self.w), google_login.client(self.w)), ("", None))
        self.assertFalse(self.w.mailbox.status()["google_ready"])
        self.w.mailbox.save_client({"client": CLIENT})
        self.assertEqual(google_login.client(self.w), (CLIENT_ID, CLIENT_SECRET))

    def test_a_client_is_accepted_as_googles_file_or_as_the_plain_pair(self):
        plain = {"client_id": OTHER_ID, "client_secret": OTHER_SECRET}
        self.assertEqual(google_login.checked_client(CLIENT), (CLIENT_ID, CLIENT_SECRET))
        self.assertEqual(google_login.checked_client(plain), (OTHER_ID, OTHER_SECRET))
        self.assertEqual(self.w.mailbox.save_client({"client": plain}), {"ready": True})
        self.assertEqual(google_login.client(self.w), (OTHER_ID, OTHER_SECRET))
        self.assertEqual(self.w.store.get("google_client", "main").keys(), {"client_id", "saved_at"})
        self.assertTrue(self.w.mailbox.status()["google_ready"])

    def test_web_clients_and_malformed_ids_and_secrets_are_refused(self):
        with self.assertRaisesRegex(ValueError, "web application.*create an OAuth client of type Desktop app"):
            google_login.checked_client({"web": CLIENT["installed"]})
        secret = CLIENT_SECRET
        for client in (None, "text", [], {}, {"installed": None}, {"installed": "text"}, {"client_secret": secret},
                       *({"client_id": identity, "client_secret": secret} for identity in (
                           5, "", "synthetic", "1234-abc.apps.googleusercontent.com.evil.test", "abc-1234.apps.googleusercontent.com",
                           "1234.apps.googleusercontent.com", "1234-ab_c.apps.googleusercontent.com", "1234-abc.apps.googleusercontent.com\n",
                           " 1234-abc.apps.googleusercontent.com", "1234-abc@apps.googleusercontent.com", "١٢٣-abc.apps.googleusercontent.com")),
                       *({"client_id": CLIENT_ID, "client_secret": value} for value in (5, "two words", "line\nbreak", "caf\u00e9", "x" * 201))):
            with self.subTest(client=client), self.assertRaisesRegex(ValueError, "not a Google OAuth client file"):
                google_login.checked_client(client)
        # Google puts the secret only into the file it offers when the client is created; a later download comes without it.
        for client in ({"client_id": CLIENT_ID}, {"client_id": CLIENT_ID, "client_secret": None}, {"installed": {"client_id": CLIENT_ID, "client_secret": ""}}):
            with self.subTest(client=client), self.assertRaisesRegex(ValueError, "has no client secret.*add a new secret.*download right then"):
                google_login.checked_client(client)
        for data in ({}, {"client": {"web": {}}}, {"client": CLIENT, "extra": 1}, {"client": {"client_id": "x", "client_secret": "y"}}, None):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.w.mailbox.save_client(data)
        self.assertEqual((self.w.store.all("google_client"), self.w.secrets.values), ([], {}))

    def test_whether_a_client_exists_is_known_without_opening_the_secret_store(self):
        self.w.mailbox.save_client({"client": CLIENT})
        self.w.secrets.reads.clear()
        self.assertEqual(google_login.client_id(self.w), CLIENT_ID)
        self.assertTrue(self.w.state()["mailbox"]["google_ready"])
        self.assertEqual(self.w.secrets.reads, [])
        self.w.secrets.delete(google_login.SECRET)  # A secret file restored without it.
        self.assertIsNone(google_login.client(self.w))


class SignInRequestTests(EmptyWorkspace):
    def setUp(self):
        super().setUp()
        self.google = self.w.mailbox.http = FakeGoogle()
        self.w.mailbox.save_client({"client": CLIENT})

    def state(self, hint=ADDRESS):
        return asked(self.w.mailbox.google_start(REDIRECT, hint))["state"]

    def test_the_address_asks_google_for_reading_only(self):
        address = self.w.mailbox.google_start(REDIRECT, ADDRESS)
        self.assertEqual(address.partition("?")[0], "https://accounts.google.com/o/oauth2/v2/auth")
        query = asked(address)
        state, challenge = query.pop("state"), query.pop("code_challenge")
        self.assertEqual(query, {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT,
                                 "scope": "https://www.googleapis.com/auth/gmail.readonly", "code_challenge_method": "S256",
                                 "access_type": "offline", "prompt": "consent", "login_hint": ADDRESS})
        self.assertRegex(state, r"^[\w-]{43,}$")
        self.assertRegex(challenge, r"^[\w-]{43}$")
        self.assertNotIn(CLIENT_SECRET, address)
        self.assertNotIn("login_hint", asked(self.w.mailbox.google_start(REDIRECT)))
        self.assertEqual(self.google.calls, [])

    def test_the_code_is_redeemed_with_the_verifier_behind_the_challenge(self):
        query = asked(self.w.mailbox.google_start(REDIRECT, ADDRESS))
        self.assertEqual(self.w.mailbox.google_finish({"state": [query["state"]], "code": [CODE], "scope": [google_login.SCOPE]}), CONNECTED)
        exchange, profile = self.google.calls
        self.assertEqual((exchange["url"], profile["url"]), ("https://oauth2.googleapis.com/token", "https://gmail.googleapis.com/gmail/v1/users/me/profile?fields=emailAddress"))
        form = dict(exchange["form"])
        verifier = form.pop("code_verifier")
        self.assertEqual(form, {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": CODE, "grant_type": "authorization_code", "redirect_uri": REDIRECT})
        self.assertRegex(verifier, r"^[\w-]{43,128}$")
        self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(), query["code_challenge"])
        self.assertNotIn(verifier, json.dumps(query))
        self.assertEqual((exchange["bearer"], profile["form"], profile["bearer"]), ("", None, ACCESS))

    def test_a_state_cannot_be_guessed_and_counts_once(self):
        first, second = self.state(), self.state()
        self.assertNotEqual(first, second)
        for guess in ("", "x", second[:-1], second + "x", second.swapcase(), "caf\u00e9", first):
            with self.subTest(guess=guess):
                self.assertIsNone(self.w.mailbox.google_finish({"state": [guess], "code": [CODE]}))
        self.assertIsNone(self.w.mailbox.google_finish({"code": [CODE]}))
        self.assertEqual(self.google.calls, [])
        self.assertEqual(self.w.mailbox.google_finish({"state": [second], "code": [CODE]}), CONNECTED)  # Wrong guesses used nothing up.
        self.assertIsNone(self.w.mailbox.google_finish({"state": [second], "code": [CODE]}))
        self.assertEqual(self.google.steps(), ["exchange", "profile"])

    def test_a_sign_in_must_come_back_within_ten_minutes(self):
        with patch("applydesk.mailbox.time") as clock:
            clock.monotonic.return_value = 1000.0
            late = self.state()
            clock.monotonic.return_value = 1601.0
            self.assertIsNone(self.w.mailbox.google_finish({"state": [late], "code": [CODE]}))
            self.assertEqual(self.google.calls, [])
            timely = self.state()
            clock.monotonic.return_value = 2200.0
            self.assertEqual(self.w.mailbox.google_finish({"state": [timely], "code": [CODE]}), CONNECTED)

    def test_a_newer_start_a_disconnect_or_another_client_voids_a_sign_in(self):
        for change in (self.state, lambda: self.w.mailbox.disconnect({}), lambda: self.w.mailbox.save_client({"client": CLIENT})):
            state = self.state()
            change()
            self.assertIsNone(self.w.mailbox.google_finish({"state": [state], "code": [CODE]}))
        self.assertEqual(self.google.calls, [])
        self.assertFalse(self.w.mailbox.status()["connected"])

    def test_without_a_client_no_sign_in_begins(self):
        self.w.store.delete("google_client", "main")
        with self.assertRaisesRegex(ValueError, "Add your Google OAuth client in Profile"):
            self.w.mailbox.google_start(REDIRECT, ADDRESS)
        self.assertIsNone(self.w.mailbox.pending)


class CallbackTests(AgentServerFixture):
    def setUp(self):
        super().setUp()
        self.google = self.workspace.mailbox.http = FakeGoogle()
        self.workspace.mailbox.save_client({"client": CLIENT})

    def get(self, path, cookie=False, host=None):
        """One GET with exactly these headers; returns the status, the headers and the body."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.putrequest("GET", path, skip_host=True)
        connection.putheader("Host", host or self.server.origin.removeprefix("http://"))
        if cookie:
            connection.putheader("Cookie", "applydesk=" + self.server.token)
        connection.endheaders()
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read().decode()
        connection.close()
        return result

    def callback(self, **answer):
        """Start a sign-in from the window and return the address Google's redirect then asks for."""
        status, headers, _ = self.get("/oauth/google/start", cookie=True)
        self.assertEqual(status, 302)
        return "/oauth/google/callback?" + urlencode({"state": asked(headers["Location"])["state"], **(answer or {"code": CODE})})

    def saved(self):
        return self.workspace.store.all("mailbox"), self.workspace.secrets.values.get(SECRET)

    def test_the_sign_in_starts_only_from_the_window(self):
        profile = self.workspace.profile()
        profile["identity"]["email"] = ADDRESS
        self.workspace.save_profile(profile)
        self.assertEqual(self.get("/oauth/google/start")[0], 403)
        self.assertEqual(self.get("/oauth/google/start", cookie=True, host=f"localhost:{self.server.server_port}")[0], 403)
        self.assertIsNone(self.workspace.mailbox.pending)
        status, headers, body = self.get("/oauth/google/start", cookie=True)
        self.assertEqual((status, body), (302, ""))
        self.assertTrue(headers["Location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
        query = asked(headers["Location"])
        self.assertEqual((query["redirect_uri"], query["login_hint"], query["client_id"]),
                         (self.server.origin + "/oauth/google/callback", ADDRESS, CLIENT_ID))
        self.assertNotIn("Set-Cookie", headers)
        self.workspace.store.delete("google_client", "main")
        status, _, body = self.get("/oauth/google/start", cookie=True)
        self.assertEqual((status, json.loads(body)), (400, {"error": "Add your Google OAuth client in Profile before you connect your email."}))

    def test_an_answer_that_no_longer_counts_is_refused_with_what_to_do_next(self):
        waiting = self.callback()
        # The same fixed page whatever was asked: it may be Google's answer to a sign-in begun too long ago or begun again since.
        page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
                '<title>ApplyDesk</title><script src="/theme.js"></script><link rel="stylesheet" href="/styles.css"></head>'
                '<body><div class="loading">This sign-in is no longer valid. Close this window and click Connect in ApplyDesk again.</div>'
                '</body></html>')
        for path in ("/oauth/google/callback", "/oauth/google/callback?code=" + CODE, "/oauth/google/callback?state=guess&code=" + CODE,
                     "/oauth/google/callback?state=%C3%A9", waiting.replace("state=", "state=x")):
            for cookie in (False, True):
                status, headers, body = self.get(path, cookie=cookie)
                self.assertEqual((status, body, headers["Content-Type"]), (403, page, "text/html; charset=utf-8"), path)
                self.assertNotIn("Set-Cookie", headers)
        # A renamed host is turned away before the answer is looked at, so it cannot use up the sign-in under way.
        status, _, body = self.get(waiting, host=f"localhost:{self.server.server_port}")
        self.assertEqual((status, json.loads(body)), (403, {"error": "Open ApplyDesk using its launcher."}))
        self.assertEqual(self.google.calls, [])
        self.assertEqual(self.get(waiting)[0], 200)

    def test_googles_answer_connects_the_mailbox_without_the_session_cookie(self):
        path = self.callback(code=CODE, scope=google_login.SCOPE)
        status, headers, body = self.get(path)
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(body, '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
                               '<title>ApplyDesk</title><script src="/theme.js"></script><link rel="stylesheet" href="/styles.css"></head>'
                               '<body><div class="loading">Your email is connected. You can close this window.</div>'
                               '<script src="/oauth-done.js"></script></body></html>')
        for secret in (*SECRETS, self.server.token, asked(path)["state"]):
            self.assertNotIn(secret, body + json.dumps(headers))
        self.assertEqual(self.workspace.state()["mailbox"], {"connected": True, "address": ADDRESS, "google_ready": True, "expired": False})
        self.assertEqual(self.google.calls[0]["form"]["redirect_uri"], self.server.origin + "/oauth/google/callback")
        for cookie in (False, True):  # Even the window cannot use the answer twice.
            status, _, again = self.get(path, cookie=cookie)
            self.assertEqual((status, "no longer valid" in again, "oauth-done.js" in again), (403, True, False))
        self.assertEqual(self.google.steps(), ["exchange", "profile"])

    def test_a_cancelled_sign_in_says_so_and_saves_nothing(self):
        for error in ("access_denied", "server_error"):
            path = self.callback(error=error, error_description="synthetic words of Google", code=CODE)
            status, headers, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn('<div class="loading">Sign-in was cancelled. You can close this window.</div><script src="/oauth-done.js"></script>', body)
            self.assertNotIn(error, body)
            self.assertNotIn("synthetic", body)
            self.assertNotIn("Set-Cookie", headers)
            self.assertEqual(self.get(path)[0], 403)
        self.assertEqual((self.google.calls, self.saved()), ([], ([], None)))

    def test_a_failed_sign_in_keeps_its_window_open_with_a_reason_of_applydesks_own(self):
        granted = {"access_token": ACCESS, "expires_in": 3599, "refresh_token": REFRESH}
        described = {"error": "invalid_grant", "error_description": "synthetic words of Google about " + CODE}
        cases = (({"exchange": (400, described)}, UNFINISHED), ({"exchange": (200, {})}, UNFINISHED),
                 ({"exchange": (200, {**granted, "refresh_token": None})}, UNFINISHED), ({"exchange": (200, {**granted, "access_token": 5})}, UNFINISHED),
                 ({"exchange": (500, granted)}, UNFINISHED), ({"exchange": OSError("synthetic")}, "Google could not be reached."),
                 ({"exchange": TimeoutError("synthetic")}, "Google could not be reached."),
                 ({"profile": (403, {"error": {"message": "synthetic"}})}, "Check that the Gmail API is enabled"),
                 ({"profile": (200, {})}, "Check that the Gmail API is enabled"), ({"profile": (200, {"emailAddress": "x" * 501})}, "Check that the Gmail API is enabled"),
                 ({"profile": OSError("synthetic")}, "Google could not be reached."))
        for answers, reason in cases:
            self.google.answers = answers
            with self.subTest(answers=answers):
                status, _, body = self.get(self.callback())
                self.assertEqual(status, 200)
                self.assertIn(reason, body)
                self.assertNotIn("oauth-done.js", body)
                for text in ("synthetic", *SECRETS):
                    self.assertNotIn(text, body)
                self.assertEqual(self.saved(), ([], None))
        self.google.answers = {}
        self.google.calls.clear()
        self.assertIn(UNFINISHED, self.get(self.callback().replace("&code=" + CODE, ""))[2])
        self.assertEqual(self.google.calls, [])
        self.workspace.secrets.fail_write = True
        self.assertIn('<div class="loading">Synthetic secret store failure</div></body>', self.get(self.callback())[2])
        self.assertEqual(self.saved(), ([], None))
        self.assertFalse(self.workspace.state()["mailbox"]["connected"])

    def test_the_page_shows_its_message_as_text(self):
        with patch.object(self.workspace.mailbox, "google_finish", return_value=("<script>alert(1)</script> & more", False)):
            body = self.get("/oauth/google/callback")[2]
        self.assertIn('<div class="loading">&lt;script&gt;alert(1)&lt;/script&gt; &amp; more</div>', body)
        self.assertNotIn("<script>alert", body)

    def test_the_exact_host_is_required(self):
        path = self.callback()
        for host in ("attacker.example", f"attacker.example:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            self.assertEqual(self.get(path, host=host)[0], 403, host)
            self.assertEqual(self.get(path, cookie=True, host=host)[0], 403, host)
        self.assertEqual(self.google.calls, [])
        self.assertEqual(self.get(path)[0], 200)  # A request under another name did not use the answer up.
        self.assertTrue(self.workspace.state()["mailbox"]["connected"])

    def test_the_closing_script_is_served_to_the_window_only(self):
        status, headers, body = self.get("/oauth-done.js", cookie=True)
        self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript"))
        self.assertIn("window.close();", body)
        self.assertEqual(self.get("/oauth-done.js")[0], 403)

    def test_a_client_file_is_saved_from_the_window(self):
        self.workspace.store.delete("google_client", "main")
        self.assertFalse(self.window("GET", "/api/state")[1]["mailbox"]["google_ready"])
        self.assertEqual(self.window("POST", "/api/mailbox/google/client", {"client": CLIENT}), (200, {"ready": True}))
        self.assertTrue(self.window("GET", "/api/state")[1]["mailbox"]["google_ready"])
        status, reply = self.window("POST", "/api/mailbox/google/client", {"client": {"web": CLIENT["installed"]}})
        self.assertEqual(status, 400)
        self.assertIn("Desktop app", reply["error"])
        self.assertEqual(self.window("POST", "/api/mailbox/google/client", {"client": CLIENT}, Cookie="")[0], 403)


class SavedSignInTests(EmptyWorkspace):
    def setUp(self):
        super().setUp()
        self.google = connect(self, self.w)

    def look(self):
        """Read the mail that arrived from now on: none, so each test sees only how the saved sign-in fared."""
        return self.w.mailbox.recent_mail(datetime.now(timezone.utc))["messages"]

    def test_the_token_and_the_client_secret_are_kept_only_with_the_secrets(self):
        self.assertEqual(self.w.secrets.values, {SECRET: REFRESH, google_login.SECRET: CLIENT_SECRET})
        record = self.w.store.get("mailbox", "main")
        self.assertEqual(record["address"], ADDRESS)
        self.assertLess((datetime.now(timezone.utc) - datetime.fromisoformat(record["connected_at"])).total_seconds(), 60)
        self.assertEqual(self.look(), [])
        self.assertEqual(self.w.store.get("mailbox", "main"), record)  # Reading keeps no token state in the record.
        database = b"".join(path.read_bytes() for path in Path(self.temp.name).rglob("*") if path.is_file())
        for secret in SECRETS:
            self.assertNotIn(secret, json.dumps(self.w.state()))
            self.assertNotIn(secret.encode(), database)

    def test_status_says_exactly_what_the_window_needs(self):
        self.assertEqual(self.w.mailbox.status(), {"connected": True, "address": ADDRESS, "google_ready": True, "expired": False})
        self.w.store.delete("google_client", "main")
        self.assertEqual(self.w.mailbox.status(), {"connected": True, "address": ADDRESS, "google_ready": False, "expired": False})
        self.w.mailbox.disconnect({})
        self.assertEqual(self.w.mailbox.status(), {"connected": False, "address": "", "google_ready": False, "expired": False})

    def test_an_expired_sign_in_is_shown_and_the_agent_is_told_what_to_ask(self):
        record = self.w.store.get("mailbox", "main")
        refusals = [(400, error) for error in ("invalid_grant", "unauthorized_client", "deleted_client", "disabled_client",
                                               "admin_policy_enforced")] + [(401, "invalid_client")]
        for status, error in refusals:
            self.google.answers = {"refresh": (status, {"error": error, "error_description": "synthetic words of Google about " + REFRESH})}
            with self.subTest(status=status, error=error), self.assertRaises(ValueError) as refused:
                self.look()
            self.assertEqual(str(refused.exception), "The user's Google sign-in has expired. Ask the user to click Connect in Profile again and to complete this step on the site.")
            self.assertEqual(self.w.mailbox.status(), {"connected": True, "address": ADDRESS, "google_ready": True, "expired": True})
            self.assertEqual(self.w.store.get("mailbox", "main"), record)
            self.google.answers = {}
            self.assertEqual(sign_in(self.w.mailbox), CONNECTED)  # Connecting again clears it.
            self.assertFalse(self.w.mailbox.status()["expired"])
            record = self.w.store.get("mailbox", "main")
        self.w.store.delete("google_client", "main")  # Without its client the saved sign-in cannot be renewed either.
        with self.assertRaisesRegex(ValueError, "sign-in has expired"):
            self.look()
        self.assertTrue(self.w.mailbox.status()["expired"])
        self.w.mailbox.disconnect({})
        self.assertFalse(self.w.mailbox.expired)

    def test_a_refusal_that_a_disconnect_caused_is_not_shown_as_expired(self):
        self.google.answers = {"refresh": (400, {"error": "invalid_grant"})}
        self.google.during["refresh"] = lambda: self.w.mailbox.disconnect({})
        with self.assertRaisesRegex(ValueError, "changed the email connection"):
            self.look()
        self.assertFalse(self.w.mailbox.expired)

    def test_a_lookup_that_outlives_a_disconnect_leaves_no_token_behind(self):
        self.google.during["refresh"] = lambda: self.w.mailbox.disconnect({})
        with self.assertRaisesRegex(ValueError, "changed the email connection"):
            self.look()
        self.assertIsNone(self.w.mailbox.access)

    def test_disconnect_forgets_everything_at_once_and_revokes_in_the_background(self):
        self.assertEqual(self.look(), [])  # Leaves a reading token in memory.
        self.assertIsNotNone(self.w.mailbox.access)
        escaped = []
        uncaught = patch.object(threading, "excepthook", escaped.append)
        uncaught.start()
        self.addCleanup(uncaught.stop)
        for answer in ((200, {}), (400, {"error": "invalid_token"}), OSError("synthetic"), RuntimeError("synthetic")):
            started, finish, revoking = threading.Event(), threading.Event(), []
            self.google.answers = {"revoke": answer}
            self.google.during["revoke"] = lambda: (revoking.append(threading.current_thread()), started.set(), finish.wait(5))
            waiting = asked(self.w.mailbox.google_start(REDIRECT))["state"]
            self.w.mailbox.expired = True
            self.google.calls.clear()
            with self.subTest(answer=answer):
                self.assertEqual(self.w.mailbox.disconnect({}), {"connected": False})
                self.assertTrue(started.wait(5))
                self.assertTrue(revoking[0].is_alive() and revoking[0] is not threading.current_thread())  # Google has not answered yet.
                self.assertEqual(self.w.mailbox.status(), {"connected": False, "address": "", "google_ready": True, "expired": False})
                self.assertEqual((self.w.store.all("mailbox"), self.w.secrets.values.get(SECRET), self.w.mailbox.access), ([], None, None))
                self.assertIsNone(self.w.mailbox.google_finish({"state": [waiting], "code": [CODE]}))
                revoke, = self.google.calls
                self.assertEqual((revoke["url"], revoke["form"], revoke["bearer"]), ("https://oauth2.googleapis.com/revoke", {"token": REFRESH}, ""))
                with self.assertRaisesRegex(ValueError, "No mailbox is connected"):
                    self.look()
            finish.set()
            revoking[0].join(5)
            self.google.answers = {}
            self.assertEqual(sign_in(self.w.mailbox), CONNECTED)
        self.assertEqual(escaped, [])
        with self.assertRaises(ValueError):
            self.w.mailbox.disconnect({"extra": 1})
        self.assertTrue(self.w.mailbox.status()["connected"])

    def test_the_mailbox_is_off_even_when_its_token_cannot_be_read(self):
        with patch.object(self.w.secrets, "get", side_effect=RuntimeError("Synthetic damage")), self.assertRaisesRegex(RuntimeError, "Synthetic damage"):
            self.w.mailbox.disconnect({})
        self.assertEqual(self.w.mailbox.status(), {"connected": False, "address": "", "google_ready": True, "expired": False})
        with self.assertRaisesRegex(ValueError, "No mailbox is connected"):
            self.look()

    def test_a_sign_in_whose_token_is_gone_is_shown_as_expired(self):
        # The secret file was restored from before the sign-in, so the mailbox record has no token.
        self.w.secrets.delete(SECRET)
        self.google.calls.clear()
        with self.assertRaisesRegex(ValueError, "sign-in has expired"):
            self.look()
        self.assertEqual(self.w.mailbox.status(), {"connected": True, "address": ADDRESS, "google_ready": True, "expired": True})
        self.assertEqual(self.w.mailbox.disconnect({}), {"connected": False})
        self.assertEqual((self.google.calls, self.w.mailbox.expired), ([], False))

    def test_a_busy_or_failing_google_is_not_taken_for_an_expired_sign_in(self):
        for answer in ((500, {"error": "internal_failure"}), (503, {"error": {"code": 503}}), (429, {"error": "rate_limit_exceeded"}),
                       (403, {"error": "rate_limit_exceeded"}), (400, {}), (400, {"error": {"message": "synthetic"}})):
            self.google.answers = {"refresh": answer}
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, "did not open the user's inbox"):
                self.look()
            self.assertFalse(self.w.mailbox.status()["expired"])

    def test_an_expired_sign_in_is_still_shown_after_a_restart_until_google_takes_it_again(self):
        record = self.w.store.get("mailbox", "main")
        self.google.answers = {"refresh": (400, {"error": "invalid_grant"})}
        with self.assertRaisesRegex(ValueError, "sign-in has expired"):
            self.look()
        self.assertEqual(self.w.store.get("mailbox", "main"), record)
        again = Mailbox(self.w)  # As the next launch builds it.
        again.http = self.google
        look = lambda: again.recent_mail(datetime.now(timezone.utc))["messages"]
        self.assertEqual(again.status(), {"connected": True, "address": ADDRESS, "google_ready": True, "expired": True})
        self.google.answers = {"refresh": OSError("synthetic")}
        with self.assertRaisesRegex(ValueError, "could not be reached"):
            look()
        self.assertTrue(again.status()["expired"])  # No answer from Google changes nothing.
        self.google.answers = {}
        self.assertEqual(look(), [])
        self.assertFalse(again.status()["expired"])
        self.assertEqual(self.w.store.get("mailbox", "main"), record)

    def test_a_reading_token_that_google_stops_taking_early_is_replaced_once(self):
        self.assertEqual(self.look(), [])  # Leaves a reading token that is good for an hour by the clock, though the Mac may sleep through it.
        saved, token, until = self.w.mailbox.access
        self.assertTrue(3400 < until - time.time() < 3600)  # Counted on the clock that also runs while the Mac sleeps.
        self.google.calls.clear()
        refusal, real = iter([(401, {"error": {"code": 401}})]), self.google.answer_list
        self.google.answer_list = lambda *details: next(refusal, None) or real(*details)
        self.assertEqual(self.look(), [])
        self.assertEqual(self.google.steps(), ["list", "refresh", "list"])
        self.google.calls.clear()
        self.google.answers = {"list": (401, {"error": {"code": 401}})}  # A new token refused as well is not replaced again.
        with self.assertRaisesRegex(ValueError, "did not open the user's inbox"):
            self.look()
        self.assertEqual(self.google.steps(), ["list", "refresh", "list"])
        self.assertFalse(self.w.mailbox.status()["expired"])
        self.google.answers, self.w.mailbox.access = {}, (saved, token, time.time() - 1)
        self.google.calls.clear()
        self.assertEqual(self.look(), [])
        self.assertEqual(self.google.steps(), ["refresh", "list"])  # A token past its time is replaced before it is offered.

    def test_a_sign_in_that_cannot_be_saved_says_so_and_is_withdrawn(self):
        first, second = threading.Event(), threading.Event()
        self.google.during["revoke"] = first.set
        self.w.mailbox.disconnect({})
        self.assertTrue(first.wait(5))
        self.google.calls.clear()
        self.google.during["revoke"] = second.set
        with patch.object(self.w.secrets, "set", side_effect=OSError("synthetic: read-only file system")):
            page = sign_in(self.w.mailbox)
        self.assertEqual(page, ("ApplyDesk could not save the sign-in on this Mac. Check that its data folder can be written and "
                                "has room, then close this window and click Connect again.", False))
        self.assertTrue(second.wait(5))
        self.assertEqual(self.google.calls[-1]["form"], {"token": REFRESH})  # Google is asked to withdraw what it just granted.
        self.assertEqual(self.w.mailbox.status(), {"connected": False, "address": "", "google_ready": True, "expired": False})
        self.assertEqual(self.w.secrets.values, {google_login.SECRET: CLIENT_SECRET})

    def test_a_sign_in_that_the_database_refuses_is_withdrawn_as_well(self):
        """SQLite reports a full disk with an error of its own kind, which is no OSError."""
        first, withdrawn, put = threading.Event(), threading.Event(), self.w.store.put
        self.google.during["revoke"] = first.set
        self.w.mailbox.disconnect({})
        self.assertTrue(first.wait(5))

        def full(kind, *record):
            if kind == "mailbox":
                raise sqlite3.OperationalError("database or disk is full")
            return put(kind, *record)
        self.google.during["revoke"] = withdrawn.set
        with patch.object(self.w.store, "put", side_effect=full):
            page = sign_in(self.w.mailbox)
        self.assertEqual(page[1], False)
        self.assertIn("could not save the sign-in", page[0])
        self.assertTrue(withdrawn.wait(5))
        self.assertFalse(self.w.mailbox.status()["connected"])
        self.assertEqual(self.w.secrets.values, {google_login.SECRET: CLIENT_SECRET})
        # A token saved earlier is put back in place of the one just withdrawn.
        self.w.secrets.set(SECRET, "earlier-token")
        with patch.object(self.w.store, "put", side_effect=full):
            sign_in(self.w.mailbox)
        self.assertEqual(self.w.secrets.values[SECRET], "earlier-token")


class Reply(io.BytesIO):
    """An answer as urllib hands it over."""

    def __init__(self, status, content):
        super().__init__(content)
        self.status = status


class CallTests(unittest.TestCase):
    def call(self, answer, *details, **more):
        """Make one call whose connection gives this answer; returns the result and the request that was sent."""
        with patch.object(google_login.ssl, "create_default_context") as context, patch.object(google_login.urllib.request, "HTTPSHandler") as https, \
                patch.object(google_login.urllib.request, "build_opener") as build:
            build.return_value.open.side_effect = answer if isinstance(answer, BaseException) else [answer]
            try:
                return google_login.call(*details, **more), build.return_value.open.call_args
            finally:
                # Certificates are checked, and a redirect is never followed.
                https.assert_called_once_with(context=context.return_value)
                build.assert_called_once_with(google_login._NoRedirect, https.return_value)

    def test_a_form_is_posted_and_a_token_travels_only_in_the_body_or_the_header(self):
        form = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "refresh_token": REFRESH, "grant_type": "refresh_token"}
        result, sent = self.call(Reply(200, b'{"access_token": "synthetic"}'), google_login.TOKEN, form=form, timeout=7)
        request = sent.args[0]
        self.assertEqual(result, (200, {"access_token": "synthetic"}))
        self.assertEqual((request.get_method(), request.full_url, sent.kwargs), ("POST", "https://oauth2.googleapis.com/token", {"timeout": 7}))
        self.assertEqual({key: values[0] for key, values in parse_qs(request.data.decode()).items()}, form)
        self.assertEqual(request.headers, {"User-agent": "ApplyDesk"})
        result, sent = self.call(Reply(200, b'{"emailAddress": "alex@example.test"}'), google_login.GMAIL + "/profile?fields=emailAddress", bearer=ACCESS)
        request = sent.args[0]
        self.assertEqual((request.get_method(), request.data, request.full_url), ("GET", None, "https://gmail.googleapis.com/gmail/v1/users/me/profile?fields=emailAddress"))
        self.assertEqual(request.headers, {"User-agent": "ApplyDesk", "Authorization": "Bearer " + ACCESS})
        self.assertEqual(sent.kwargs, {"timeout": google_login.TIMEOUT})

    def test_a_refusal_is_returned_with_its_status_and_anything_unreadable_as_nothing(self):
        refusal = urllib.error.HTTPError(google_login.TOKEN, 400, "Bad Request", {}, io.BytesIO(b'{"error": "invalid_grant"}'))
        self.assertEqual(self.call(refusal, google_login.TOKEN, form={"token": REFRESH})[0], (400, {"error": "invalid_grant"}))
        for content in (b"", b"<html>Sign in to this network</html>", b"[1]", b'"text"', b"\xff", b"[" * 100000):
            with self.subTest(content=content[:40]):
                self.assertEqual(self.call(Reply(200, content), google_login.GMAIL + "/messages")[0], (200, {}))
        with patch.object(google_login, "MAX_REPLY", 20):
            self.assertEqual(self.call(Reply(200, b'{"raw": "' + b"a" * 20 + b'"}'), google_login.GMAIL + "/messages/m1")[0], (200, {}))
            self.assertEqual(self.call(Reply(200, b'{"raw": "aaaaaaaa"}'), google_login.GMAIL + "/messages/m1")[0], (200, {"raw": "aaaaaaaa"}))

    def test_failures_say_nothing_about_the_request(self):
        secret = "synthetic detail naming " + REFRESH

        class Stalled(Reply):
            def read1(self, size):
                raise TimeoutError(secret)

        class Cut(Reply):
            def read1(self, size):
                raise http.client.IncompleteRead(b"", 5)

        for answer, kind in ((urllib.error.URLError(OSError(secret)), OSError), (OSError(secret), OSError), (Cut(200, b""), OSError),
                             (urllib.error.URLError(TimeoutError(secret)), TimeoutError), (TimeoutError(secret), TimeoutError), (Stalled(200, b""), TimeoutError)):
            with self.subTest(answer=answer), self.assertRaises(OSError) as failure:
                self.call(answer, google_login.TOKEN, form={"refresh_token": REFRESH})
            self.assertEqual((isinstance(failure.exception, TimeoutError), failure.exception.__cause__, failure.exception.__suppress_context__),
                             (kind is TimeoutError, None, True))
            self.assertNotIn("synthetic", str(failure.exception))

    def test_a_reply_still_arriving_when_the_time_is_up_is_abandoned(self):
        with patch.object(google_login, "time") as clock, self.assertRaises(TimeoutError):
            clock.monotonic.side_effect = [100.0, 100.5, 111.0]
            self.call(Reply(200, b"x" * 200000), google_login.GMAIL + "/messages/m1", bearer=ACCESS)

    def test_no_other_address_is_ever_called(self):
        for url in ("https://attacker.example/token", "http://oauth2.googleapis.com/token", "https://gmail.googleapis.com.attacker.example/gmail/v1/users/me/profile",
                    "https://gmail.googleapis.com/gmail/v1/users/someone/profile", "file:///etc/hosts", google_login.AUTHORIZATION):
            with self.subTest(url=url), patch.object(google_login.urllib.request, "build_opener") as build, self.assertRaises(ValueError):
                google_login.call(url, form={"token": REFRESH})
            build.assert_not_called()


class ConnectionTests(unittest.TestCase):
    """The real connection code, against a server on this Mac that answers in place of Google's addresses."""

    def setUp(self):
        self.seen, self.answers = [], {}  # Path -> (status, redirect target, body, seconds before answering).
        test = self

        class Answering(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                test.seen.append((self.command, self.path, self.headers.get("Content-Type"), self.headers.get("Authorization"),
                                  self.headers.get("User-Agent"), sent))
                status, target, body, pause = test.answers[self.path.partition("?")[0]]
                time.sleep(pause)
                try:
                    self.send_response(status)
                    if target:
                        self.send_header("Location", target)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # The caller gave up waiting.

            do_POST = do_GET

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answering)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()  # Shuts down at once.
        self.addCleanup(self.server.shutdown)
        here = f"http://127.0.0.1:{self.server.server_port}"
        for change in (patch.object(google_login, "TOKEN", here + "/token"), patch.object(google_login, "GMAIL", here + "/gmail"),
                       patch.dict(os.environ, {"no_proxy": "*"})):  # A proxy on the developer's Mac is not asked for this Mac's own address.
            change.start()
            self.addCleanup(change.stop)

    def test_a_form_is_posted_and_mail_is_read_with_the_token_in_a_header(self):
        self.answers = {"/token": (200, "", b'{"access_token": "synthetic"}', 0), "/gmail/profile": (200, "", b'{"emailAddress": "alex@example.test"}', 0)}
        form = {"refresh_token": REFRESH, "grant_type": "refresh_token"}
        self.assertEqual(google_login.call(google_login.TOKEN, form=form), (200, {"access_token": "synthetic"}))
        self.assertEqual(google_login.call(google_login.GMAIL + "/profile?fields=emailAddress", bearer=ACCESS), (200, {"emailAddress": ADDRESS}))
        self.assertEqual(self.seen, [("POST", "/token", "application/x-www-form-urlencoded", None, "ApplyDesk", urlencode(form)),
                                     ("GET", "/gmail/profile?fields=emailAddress", None, "Bearer " + ACCESS, "ApplyDesk", "")])

    def test_a_refusal_keeps_its_status_and_a_redirect_is_not_followed(self):
        self.answers = {"/token": (400, "", b'{"error": "invalid_grant"}', 0), "/gmail/messages": (302, "/gmail/elsewhere", b"", 0)}
        self.assertEqual(google_login.call(google_login.TOKEN, form={"refresh_token": REFRESH}), (400, {"error": "invalid_grant"}))
        self.assertEqual(google_login.call(google_login.GMAIL + "/messages", bearer=ACCESS), (302, {}))
        self.assertEqual([request[1] for request in self.seen], ["/token", "/gmail/messages"])  # The token went nowhere else.

    def test_a_slow_or_absent_server_is_given_up(self):
        self.answers = {"/gmail/messages": (200, "", b"{}", 3)}
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            google_login.call(google_login.GMAIL + "/messages", bearer=ACCESS, timeout=0.2)
        self.assertLess(time.monotonic() - started, 2.5)
        self.server.shutdown()
        self.server.server_close()
        with self.assertRaises(OSError) as absent:
            google_login.call(google_login.GMAIL + "/messages", bearer=ACCESS, timeout=2)
        self.assertNotIsInstance(absent.exception, TimeoutError)
        self.assertNotIn(str(self.server.server_port), str(absent.exception))


if __name__ == "__main__":
    unittest.main()
