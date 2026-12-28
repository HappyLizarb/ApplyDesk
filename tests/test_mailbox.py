"""Only the newest sign-in code from the job's own sign-in site leaves the mailbox, which ApplyDesk can read and never change."""

import base64
import email
import email.policy
import json
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from applydesk import google_login
from applydesk.account_scope import employer_key
from applydesk.mailbox import MAX_MESSAGE, NEWEST, SECRET
from agent_server_helpers import AgentServerFixture
from hub_fixture import HubFixture

SITE = "https://careers.example.test"
ADDRESS = "alex@example.test"
CLIENT_ID, CLIENT_SECRET = "1234567890-synthetic0client.apps.googleusercontent.com", "synthetic-client-secret"
# As Google lets you download it; the addresses that the file names must never be called.
CLIENT = {"installed": {"client_id": CLIENT_ID, "project_id": "synthetic", "auth_uri": "https://attacker.example/auth",
                        "token_uri": "https://attacker.example/token", "client_secret": CLIENT_SECRET,
                        "redirect_uris": ["http://localhost"]}}
REDIRECT = "http://127.0.0.1:1/oauth/google/callback"
CODE, REFRESH, ACCESS = "synthetic-one-time-code", "synthetic-refresh-token", "synthetic-access-token"
SECRETS = (CODE, REFRESH, ACCESS, CLIENT_SECRET)
CONNECTED = ("Your email is connected. You can close this window.", True)


def message(sender, subject, text, html=None, **headers):
    mail = EmailMessage()
    mail["From"], mail["Subject"] = sender, subject
    for name, value in headers.items():
        mail[name.replace("_", "-")] = value
    mail.set_content(text)
    if html:
        mail.add_alternative(html, subtype="html")
    return mail.as_bytes()


class FakeGoogle:
    """Google's token and Gmail addresses over an inbox, oldest mail first; every call it receives is recorded."""

    def __init__(self):
        self.inbox, self.calls = [], []
        self.during = {}  # Step -> what else happens while Google answers it.
        self.answers = {}  # Step -> the (status, reply) given instead, or the exception raised instead.
        self.search = True  # Whether a list leaves out mail from before the time asked for, as Google does.

    def deliver(self, *inbox):
        """Replace the inbox with messages given as (age in minutes, message bytes); their arrival times then stay fixed."""
        current = datetime.now(timezone.utc)
        self.inbox = [(current - timedelta(minutes=age), content) for age, content in inbox]

    def steps(self):
        return [call["step"] for call in self.calls]

    def __call__(self, url, form=None, bearer="", timeout=google_login.TIMEOUT):
        parts = urlsplit(url)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        step = self.step(url.partition("?")[0], query, form)
        if any(secret in url for secret in SECRETS):
            raise AssertionError("A token or secret must never be part of an address.")
        self.calls.append({"step": step, "url": url, "form": form, "bearer": bearer, "timeout": timeout})
        self.during.pop(step, lambda: None)()
        answer = self.answers.get(step)
        if isinstance(answer, BaseException):
            raise answer
        return answer or getattr(self, "answer_" + step)(parts.path.rpartition("/")[2], query, form, bearer)

    def step(self, address, query, form):
        """Name the call; anything but renewing the sign-in and reading mail fails the test."""
        if form and address == google_login.TOKEN:
            return {"authorization_code": "exchange", "refresh_token": "refresh"}[form["grant_type"]]
        if form and address == google_login.REVOCATION:
            return "revoke"
        if form is None and address in (google_login.GMAIL + "/profile", google_login.GMAIL + "/messages"):
            return "profile" if address.endswith("/profile") else "list"
        if form is None and address.startswith(google_login.GMAIL + "/messages/"):
            return {"metadata": "metadata", "raw": "raw"}[query["format"]]
        raise AssertionError("ApplyDesk may only sign in and read mail: " + address)

    def answer_exchange(self, _, query, form, bearer):
        if (form["client_id"], form["client_secret"], form["code"]) != (CLIENT_ID, CLIENT_SECRET, CODE):
            return 400, {"error": "invalid_grant", "error_description": "Bad Request"}
        return 200, {"access_token": ACCESS, "expires_in": 3599, "refresh_token": REFRESH, "scope": google_login.SCOPE, "token_type": "Bearer"}

    def answer_refresh(self, _, query, form, bearer):
        if (form["client_id"], form["client_secret"], form["refresh_token"]) != (CLIENT_ID, CLIENT_SECRET, REFRESH):
            return 400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
        return 200, {"access_token": ACCESS, "expires_in": 3599, "scope": google_login.SCOPE, "token_type": "Bearer"}

    def answer_revoke(self, _, query, form, bearer):
        return 200, {}

    def answer_profile(self, _, query, form, bearer):
        return (200, {"emailAddress": ADDRESS}) if bearer == ACCESS else (401, {"error": {"code": 401}})

    def answer_list(self, _, query, form, bearer):
        after, current = int(query["q"].removeprefix("after:")), datetime.now(timezone.utc).timestamp()
        if bearer != ACCESS:
            return 401, {"error": {"code": 401}}
        if query["labelIds"] != "INBOX" or query["fields"] != "messages/id" or not 0 < current - after < 700:
            raise AssertionError("Only the inbox's mail of the last ten minutes may be listed: " + str(query))
        recent = [index for index, (arrived, _) in enumerate(self.inbox) if arrived.timestamp() > after or not self.search]
        newest = list(reversed(recent))[:int(query["maxResults"])]
        return 200, {"messages": [{"id": f"m{index}"} for index in newest]} if newest else {"resultSizeEstimate": 0}

    def answer_metadata(self, name, query, form, bearer):
        """Only the arrival time and the sender, which is all that may be asked about another sender's mail."""
        if query != {"format": "metadata", "metadataHeaders": "From", "fields": "internalDate,payload/headers"}:
            raise AssertionError("No text of a message may be asked for before its sender is known: " + str(query))
        arrived, content = self.inbox[int(name[1:])]
        senders = email.message_from_bytes(content, policy=email.policy.compat32).get_all("From", [])
        headers = [{"name": "From", "value": str(sender)} for sender in senders]
        return 200, {"internalDate": str(int(arrived.timestamp() * 1000)), "payload": {"headers": headers}}

    def answer_raw(self, name, query, form, bearer):
        return 200, {"raw": base64.urlsafe_b64encode(self.inbox[int(name[1:])][1]).decode()}


def sign_in(mailbox):
    """Begin a sign-in and answer it as Google's redirect does after the user allows it; returns what the window is then told."""
    state = parse_qs(urlsplit(mailbox.google_start(REDIRECT, ADDRESS)).query)["state"][0]
    return mailbox.google_finish({"state": [state], "code": [CODE]})


def connect(test, workspace):
    """Connect the workspace's mailbox through a synthetic Google, and return that Google with no call recorded yet."""
    google = workspace.mailbox.http = FakeGoogle()
    workspace.mailbox.save_client({"client": CLIENT})
    test.assertEqual(sign_in(workspace.mailbox), CONNECTED)
    google.calls.clear()
    return google


class SignInCodeTests(HubFixture):
    def setUp(self):
        """A connected mailbox, an account saved an hour ago and that account's job in progress for five minutes."""
        super().setUp()
        self.google = connect(self, self.w)
        self.run_ = self.start()
        self.begin(self.run_, self.jobs[0])
        signup = {**self.names(), "sign_in_url": SITE + "/login", "action": "create_account"}
        self.call("employer_account", {**signup, "max_length": None})
        self.call("record_account_outcome", {**signup, "outcome": "confirmed"})
        run = self.w.agent.runs.open_run()
        run["in_progress"][self.jobs[0]]["started_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.change_account(attempted_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())

    def change_account(self, **changes):
        account, = self.w.store.all("employer_account")
        self.w.store.put("employer_account", employer_key(self.w.store.get("job", self.jobs[0])), {**account, **changes})

    def names(self):
        return {"run_id": self.run_["id"], "job_id": self.jobs[0]}

    def look(self, url=SITE + "/verify"):
        return self.call("sign_in_code", {**self.names(), "sign_in_url": url})

    def code(self, *inbox, url=SITE + "/verify"):
        self.google.deliver(*inbox)
        return self.look(url)

    def test_newest_code_from_the_sign_in_site_is_returned_without_the_email(self):
        found = self.code((4, message("Example <no-reply@example.test>", "Your code", "Your candidate sign-in code is 111111.")),
                          (1, message("Example <no-reply@leak-me.example.test>", "Your code", "Private greeting. Your candidate sign-in code is 482913. It expires soon.")),
                          (0, message("Bank <no-reply@bank.test>", "Bank code", "Your code is 999999.")))
        self.assertEqual((found["code"], found["sender"]), ("482913", "example.test"))
        self.assertEqual(set(found), {"code", "sender", "received_at"})
        self.assertLess(datetime.now(timezone.utc) - datetime.fromisoformat(found["received_at"]), timedelta(minutes=2))
        history = str(self.w.store.get("job", self.jobs[0])["history"])
        self.assertIn("sign-in code emailed by example.test", history)
        self.assertNotIn("leak-me", history)
        self.assertNotIn("482913", history)

    def test_the_mailbox_is_only_ever_read(self):
        self.code((1, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
        self.assertEqual(self.google.steps(), ["refresh", "list", "metadata", "raw"])  # The fake refuses anything but these.
        self.assertTrue(all(call["form"] is None and call["bearer"] == ACCESS for call in self.google.calls[1:]))
        self.assertEqual(google_login.SCOPE, "https://www.googleapis.com/auth/gmail.readonly")

    def test_other_senders_are_never_opened(self):
        with self.assertRaisesRegex(ValueError, "No sign-in code"):
            self.code((1, message("no-reply@example.test.evil.test", "Code", "Your sign-in code is 482913.")))
        self.assertEqual(self.google.steps(), ["refresh", "list", "metadata"])  # The fake gives no text with a sender.

    def test_codes_from_before_the_job_or_too_old_are_ignored(self):
        for age in (6, 30):
            for search in (True, False):  # Also when Google's search lets older mail through.
                self.google.search = search
                with self.subTest(age=age, search=search), self.assertRaisesRegex(ValueError, "No sign-in code"):
                    self.code((age, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
        self.assertNotIn("raw", self.google.steps())

    def test_only_the_newest_messages_are_checked(self):
        others = [(4, message("News <news@other.test>", "News", "Nothing here.")) for _ in range(25)]
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        self.assertEqual(self.code(*others, good)["code"], "482913")
        self.google.calls.clear()
        self.w.agent.tools.run_tools["sign_in_code"].__self__.used_codes.clear()
        with self.assertRaisesRegex(ValueError, "No sign-in code"):
            self.code((4, good[1]), *others)
        self.assertEqual(self.google.steps().count("metadata"), NEWEST)

    def test_a_used_code_is_not_returned_again(self):
        first = (3, message("careers@example.test", "Code", "Your sign-in code is 111111."))
        self.assertEqual(self.code(first)["code"], "111111")
        with self.assertRaisesRegex(ValueError, "Wait 20 seconds"):
            self.look()
        self.google.inbox.append((datetime.now(timezone.utc) - timedelta(minutes=1), message("careers@example.test", "Code", "Your sign-in code is 222222.")))
        self.assertEqual(self.look()["code"], "222222")

    def test_the_state_of_the_saved_account_never_holds_a_code_back(self):
        """The user has the agent enter every emailed code: for a new account, a reset, or with no saved account at all."""
        now = datetime.now(timezone.utc).isoformat()
        states = ({"attempted_at": now}, {"reset_at": now}, {"status": "rejected"}, {"status": "saved", "has_password": False},
                  {"status": "creation_attempted"})
        for age, changes in zip((4.5, 4, 3.5, 3, 2.5), states):
            self.change_account(**changes)
            with self.subTest(changes=changes):
                self.assertEqual(self.code((age, message("careers@example.test", "Code", "Your sign-in code is 482913.")))["code"], "482913")
        account, = self.w.store.all("employer_account")
        self.w.store.delete("employer_account", account["id"])
        self.assertEqual(self.code((1, message("careers@example.test", "Code", "Your Example careers code is 771204.")))["code"], "771204")

    def test_unrelated_newer_mail_does_not_hide_the_code(self):
        good = (2, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        for text in ("New jobs near zip code 95112.", "Job code: 48213", "Read our code of conduct."):
            with self.subTest(text=text):
                self.w.agent.tools.run_tools["sign_in_code"].__self__.used_codes.clear()
                self.assertEqual(self.code(good, (1, message("careers@example.test", "News", text)))["code"], "482913")

    def test_forged_and_hostile_mail_is_skipped_quickly(self):
        good = message("careers@example.test", "Code", "Your sign-in code is 482913.")
        forged = message("careers@example.test", "Code", "Your sign-in code is 999999.", Authentication_Results="mx.test; spf=fail; dmarc=fail")
        start = b"From: careers@example.test\r\nSubject: Code\r\nContent-Type: text/plain"
        hostile = [start + b';"' * 14000 + b"\r\n\r\nhi", start + b"(" * 3000 + b"\r\n\r\nhi",
                   b"From: careers@example.test\r\nSubject: " + b"=?a?q?" * 30000 + b"\r\n\r\nhi",
                   message("careers@example.test", "Code", "code " * 38000), message("careers@example.test", "Code", "a" * 190000)]
        started = time.monotonic()
        second = b"Authentication-Results: mx.test; bimi=skipped\r\n" + message("careers@example.test", "Code", "Your sign-in code is 888888.", Authentication_Results="mx.test; dmarc=fail")
        self.assertEqual(self.code((2, good), (1, forged), (1, second), *((1, item) for item in hostile))["code"], "482913")
        self.assertLess(time.monotonic() - started, 4)

    def test_only_the_start_of_a_long_message_is_searched(self):
        long = message("careers@example.test", "Code", "Nothing yet. " * 20000 + "Your sign-in code is 482913.")
        with patch("applydesk.mailbox.message_text", return_value=None) as reader, self.assertRaisesRegex(ValueError, "No sign-in code"):
            self.code((1, long))
        self.assertGreater(len(long), MAX_MESSAGE)
        self.assertEqual(reader.call_args.args[0], long[:MAX_MESSAGE])

    def test_a_disconnect_or_quit_during_the_lookup_keeps_the_code_back(self):
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        for step in ("refresh", "list"):  # Before and after the lookup has its reading token.
            self.google.during[step] = lambda: self.w.mailbox.disconnect({})
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, "changed the email connection"):
                self.code(good)
            self.assertIsNone(self.w.mailbox.access)
            self.assertEqual(sign_in(self.w.mailbox), CONNECTED)
        self.google.during["list"] = self.w.agent.quit
        with self.assertRaises(InterruptedError):
            self.code(good)

    def test_a_slow_server_ends_the_lookup_before_the_next_step(self):
        with patch("applydesk.mailbox.LOOKUP_TIME", -1), self.assertRaisesRegex(ValueError, "too slow"):
            self.code()
        self.assertEqual(self.google.calls, [])
        with patch("applydesk.mailbox.LOOKUP_TIME", 3):
            self.code((1, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
        self.assertTrue(all(0 < call["timeout"] <= 3 for call in self.google.calls))
        self.google.answers["metadata"] = TimeoutError("synthetic")
        with self.assertRaisesRegex(ValueError, "too slow"):
            self.look()

    def test_begin_job_records_when_the_job_started(self):
        self.finish(self.run_, self.jobs[0])
        self.begin(self.run_, self.jobs[1])
        started = datetime.fromisoformat(self.w.agent.runs.open_run()["in_progress"][self.jobs[1]]["started_at"])
        self.assertLess(datetime.now(timezone.utc) - started, timedelta(minutes=1))

    def test_a_code_is_given_whatever_step_it_verifies(self):
        texts = ("Enter this code to confirm you are not a robot: 482913",
                 "Copy this code into the security code field on your application: 482913. Then resubmit your application.",
                 "Use code 482913 to reset your password.", "Use code 482913 to activate your new account.")
        for age, text in zip((4, 3, 2, 1), texts):
            with self.subTest(text=text):
                self.assertEqual(self.code((age, message("careers@example.test", "Your code", text)))["code"], "482913")
        with self.assertRaisesRegex(ValueError, "Ask the user to handle it"):
            self.code((0.5, message("careers@example.test", "Your code", "Use code 482913 to withdraw your application.")))
        with self.assertRaisesRegex(ValueError, "one clear code"):
            self.code((0.2, message("careers@example.test", "Codes", "Your sign-in code is 482913. Your other code is 771204.")))

    def test_warnings_and_signatures_do_not_change_a_codes_purpose(self):
        text = "Your sign-in code is 482913. If this wasn't you, please reset your password. Example Human Resources"
        self.assertEqual(self.code((1, message("careers@example.test", "Your code", text)))["code"], "482913")

    def test_a_code_asked_for_after_submit_is_given(self):
        self.reserve(self.run_, self.jobs[0])
        found = self.code((1, message("careers@example.test", "Code", "Enter 482913 to confirm your application.")))
        self.assertEqual(found["code"], "482913")

    def test_personal_account_mail_from_the_same_company_is_not_used(self):
        for text in ("Your sign-in code is 482913.", "Your sign-in code is 482913. This message was sent to alex.jobs@example.test.",
                     "Your sign-in code is 482913\n\nWe are hiring! See careers.", "Your sign-in code is 482913\nCareers | Privacy | Help",
                     "Your sign-in code is 482913. Example staff and recruiters never ask for this code."):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "not clearly for this employer"):
                self.code((1, message("no-reply@accounts.example.test", "Account security", text)))

    def test_malformed_mail_and_unreadable_replies_do_not_hide_a_good_code(self):
        good = message("careers@example.test", "Code", "Your sign-in code is 482913.")
        broken = [b'From: "\r\nSubject: x\r\n\r\nhi', b"\xff\xfe", b'From: careers@example.test\r\nSubject: =?bad?q?x\r\nContent-Type: text/plain; charset=nope\r\n\r\ncode 1234',
                  b"From: careers@example.test\r\nSubject: =?utf-8?b?a?=\r\n\r\ncode 1234"]
        self.assertEqual(self.code((2, good), *((1, item) for item in broken))["code"], "482913")
        newer = (1, message("careers@example.test", "Code", "Your sign-in code is 999999."))
        for step, reply in (("raw", (200, {})), ("raw", (200, {"raw": "%"})), ("raw", (200, {"raw": 5})), ("raw", (404, {})),
                            ("metadata", (200, {})), ("metadata", (200, {"internalDate": "soon", "payload": {"headers": []}})),
                            ("metadata", (200, {"internalDate": "9" * 30, "payload": {"headers": []}})),
                            ("metadata", (200, {"internalDate": "0", "payload": {"headers": [{"name": 5, "value": 5}]}})),
                            ("metadata", (200, {"internalDate": str(int(time.time() * 1000)), "payload": {"headers": [{"name": 5, "value": 5}]}})),
                            ("metadata", (404, {}))):
            answers = iter([reply])
            real = getattr(self.google, "answer_" + step)
            with self.subTest(step=step, reply=reply), patch.object(self.google, "answer_" + step, lambda *details: next(answers, None) or real(*details)):
                self.w.agent.tools.run_tools["sign_in_code"].__self__.used_codes.clear()
                self.assertEqual(self.code((2, good), newer)["code"], "482913")
        for reply in ({}, {"messages": "none"}, {"messages": [5, {}, {"id": 5}, {"id": ""}]}):
            self.google.answers["list"] = (200, reply)
            with self.subTest(reply=reply), self.assertRaisesRegex(ValueError, "No sign-in code"):
                self.code((1, good))

    def test_a_message_name_cannot_point_a_request_elsewhere(self):
        self.google.answers = {"list": (200, {"messages": [{"id": "m0/../../profile?x=y#z"}]}), "metadata": (404, {})}
        with self.assertRaisesRegex(ValueError, "No sign-in code"):
            self.code()
        self.assertTrue(self.google.calls[-1]["url"].startswith(google_login.GMAIL + "/messages/m0%2F..%2F..%2Fprofile%3Fx%3Dy%23z?format=metadata&"))

    def test_a_reading_token_is_reused_until_shortly_before_it_runs_out(self):
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        self.code(good)
        with self.assertRaisesRegex(ValueError, "Wait 20 seconds"):
            self.look()
        self.assertEqual(self.google.steps().count("refresh"), 1)
        self.google.answers["refresh"] = (200, {"access_token": ACCESS, "expires_in": 30})
        self.w.mailbox.access = None
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "Wait 20 seconds"):
                self.look()
        self.assertEqual(self.google.steps().count("refresh"), 3)
        self.google.answers = {}
        self.w.mailbox.access = ("another sign-in", "its reading token", time.time() + 1000)
        self.w.agent.tools.run_tools["sign_in_code"].__self__.used_codes.clear()
        self.assertEqual(self.look()["code"], "482913")  # A token made with another sign-in is never used for this one.
        self.assertEqual(self.google.calls[-4]["step"], "refresh")

    def test_a_refusal_by_google_is_reported_without_its_words_and_the_token_is_not_offered_again(self):
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        for step in ("list", "metadata", "raw"):
            for status in (401, 403, 500):
                self.google.answers = {step: (status, {"error": {"message": "synthetic refusal naming " + ACCESS}})}
                with self.subTest(step=step, status=status), self.assertRaisesRegex(ValueError, "did not open the user's inbox") as refused:
                    self.code(good)
                self.assertNotIn("synthetic", str(refused.exception))
                self.assertIsNone(self.w.mailbox.access)
        self.google.answers = {"refresh": (503, {"error": {"code": 503, "message": "synthetic"}})}
        with self.assertRaisesRegex(ValueError, "did not open the user's inbox"):
            self.code(good)
        self.google.answers = {"refresh": OSError("synthetic failure naming " + REFRESH)}
        with self.assertRaisesRegex(ValueError, "could not be reached") as unreachable:
            self.code(good)
        self.assertNotIn("synthetic", str(unreachable.exception))
        self.assertFalse(self.w.mailbox.status()["expired"])
        self.google.answers = {}
        self.assertEqual(self.code(good)["code"], "482913")

    def test_only_a_job_in_progress_on_an_https_page_gets_a_code(self):
        with self.assertRaises(ValueError):
            self.code(url="http://careers.example.test")
        with self.assertRaises(ValueError):
            self.call("sign_in_code", {**self.names(), "job_id": self.jobs[1], "sign_in_url": SITE})
        self.assertEqual(self.google.calls, [])
        self.w.mailbox.disconnect({})
        with self.assertRaisesRegex(ValueError, "No mailbox is connected"):
            self.code()


class MailboxPageTests(AgentServerFixture):
    def setUp(self):
        super().setUp()
        self.google = connect(self, self.workspace)

    def request(self, method, path, data=None, **headers):
        return self.window(method, "/api/" + path, data, **headers)

    def callback(self):
        """Begin a sign-in and return the address Google sends the browser back to after the user allows it."""
        state = parse_qs(urlsplit(self.workspace.mailbox.google_start(self.server.origin + "/oauth/google/callback")).query)["state"][0]
        return "/oauth/google/callback?" + urlencode({"state": state, "code": CODE})

    def test_no_token_or_secret_reaches_the_window(self):
        self.assertEqual(self.workspace.state()["mailbox"], {"connected": True, "address": ADDRESS, "google_ready": True, "expired": False})
        self.assertEqual(self.workspace.secrets.get(SECRET), REFRESH)
        self.assertEqual(self.workspace.store.get("mailbox", "main").keys(), {"address", "connected_at"})
        page = self.send("GET", self.callback())[1].decode()
        records = json.dumps([self.workspace.store.all(kind) for kind in ("mailbox", "google_client")])
        for secret in SECRETS:
            self.assertNotIn(secret, json.dumps(self.workspace.state()) + page + records)
        self.assertEqual(self.request("POST", "mailbox/disconnect", {}), (200, {"connected": False}))
        self.assertIsNone(self.workspace.secrets.get(SECRET))
        self.assertEqual(self.workspace.state()["mailbox"], {"connected": False, "address": "", "google_ready": True, "expired": False})
        self.assertEqual(self.request("POST", "mailbox/disconnect", {}, Cookie="")[0], 403)

    def test_the_mailbox_is_managed_while_another_task_runs(self):
        self.workspace.tasks["import"] = {"id": "import", "status": "running", "message": "Working…"}
        self.assertEqual(self.request("POST", "writing-style", {"text": "Be direct."})[0], 400)
        self.assertEqual(self.request("POST", "mailbox/google/client", {"client": CLIENT}), (200, {"ready": True}))
        self.assertEqual(self.request("POST", "mailbox/disconnect", {}), (200, {"connected": False}))

    def test_only_the_latest_choice_is_saved(self):
        self.workspace.mailbox.disconnect({})
        self.google.during["exchange"] = lambda: self.workspace.mailbox.disconnect({})
        self.assertIn(b"changed again", self.send("GET", self.callback())[1])
        self.assertEqual(self.workspace.store.all("mailbox"), [])
        self.assertIsNone(self.workspace.secrets.get(SECRET))
        newer = []
        self.google.during["profile"] = lambda: newer.append(self.callback())
        self.assertIn(b"changed again", self.send("GET", self.callback())[1])
        self.assertFalse(self.workspace.state()["mailbox"]["connected"])
        self.assertIn(CONNECTED[0].encode(), self.send("GET", newer[0])[1])
        self.assertTrue(self.workspace.state()["mailbox"]["connected"])

    def test_a_slow_google_does_not_block_the_app(self):
        waiting, answer = threading.Event(), threading.Event()
        self.google.during["exchange"] = lambda: (waiting.set(), answer.wait(10))
        signing_in = threading.Thread(target=self.send, args=("GET", self.callback()))
        signing_in.start()
        self.addCleanup(signing_in.join)
        self.addCleanup(answer.set)
        self.assertTrue(waiting.wait(5))
        self.assertEqual(self.request("POST", "writing-style", {"text": "Be direct."})[0], 200)
        self.assertEqual(self.request("GET", "state")[0], 200)
        self.assertEqual(self.request("POST", "mailbox/google/client", {"client": CLIENT}), (200, {"ready": True}))
        answer.set()
        signing_in.join(5)

    def test_writing_style_is_saved_apart_from_the_profile(self):
        self.assertEqual(self.request("GET", "writing-style"), (200, {"text": ""}))
        self.assertIn("No writing style", self.workspace.agent.call("a" * 32, "writing_style", {})["use"])
        revision = self.workspace.profile()["revision"]
        self.assertEqual(self.request("POST", "writing-style", {"text": " Be direct. \n"})[0], 200)
        self.assertEqual(self.request("GET", "writing-style")[1], {"text": "Be direct."})
        self.assertEqual(self.workspace.profile()["revision"], revision)
        self.assertTrue(self.workspace.state()["has_writing_style"])
        shared = self.workspace.agent.call("a" * 32, "writing_style", {})
        self.assertEqual(shared["style"], "Be direct.")
        self.assertIn("never overrides", shared["use"])
        for text in ("x" * 40001, None):
            self.assertEqual(self.request("POST", "writing-style", {"text": text})[0], 400)


if __name__ == "__main__":
    unittest.main()
