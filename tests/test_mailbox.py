"""Only the newest sign-in code from the job's own sign-in site leaves the mailbox, and nothing in it changes."""

import imaplib
import json
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from unittest.mock import patch

from applydesk.mailbox import MONTHS, SECRET, _client, mail_server
from applydesk.account_scope import employer_key
from agent_server_helpers import AgentServerFixture
from hub_fixture import HubFixture

SITE = "https://careers.example.test"
DETAILS = {"provider": "gmail", "server": "", "address": "alex@example.test", "password": "synthetic app password"}


def message(sender, subject, text, html=None, **headers):
    mail = EmailMessage()
    mail["From"], mail["Subject"] = sender, subject
    for name, value in headers.items():
        mail[name.replace("_", "-")] = value
    mail.set_content(text)
    if html:
        mail.add_alternative(html, subtype="html")
    return mail.as_bytes()


class FakeImap:
    """An inbox of (age in minutes, message bytes) that records every command it receives."""

    def __init__(self, inbox):
        self.inbox, self.commands, self.refuse, self.date_last = inbox, [], False, False
        self.during = {}  # Command name -> what else happens while the server answers it.

    def __call__(self, server):
        self.commands.append(("connect", server))
        return self

    def login(self, address, password):
        self.commands.append(("login",))
        if self.refuse:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] " + password)

    def select(self, mailbox, readonly=False):
        self.commands.append(("select", mailbox, readonly))
        self.during.pop("select", lambda: None)()
        return "OK", [b"1"]

    def uid(self, command, *arguments):
        self.commands.append((command, *arguments))
        current = datetime.now(timezone.utc)
        if command == "SEARCH":
            self.during.pop("SEARCH", lambda: None)()
            _, key, since = arguments
            day, month, year = since.split("-")
            first = datetime(int(year), MONTHS.index(month) + 1, int(day), tzinfo=timezone.utc)
            if key != "SINCE" or not 0 < (current - first).days < 3:
                raise AssertionError("The search must cover today and yesterday: " + str(arguments))
            return "OK", [" ".join(str(n) for n in range(len(self.inbox))).encode()]
        age, content = self.inbox[int(arguments[0])]
        if "HEADER.FIELDS" in arguments[1]:  # Only the named header is returned, as a real server does.
            name = arguments[1].partition("(")[2].partition("(")[2].partition(")")[0].lower().encode()
            content = b"".join(line + b"\r\n" for line in content.splitlines() if line.lower().startswith(name + b":")) + b"\r\n"
        arrived = (current - timedelta(minutes=age)).strftime("%d-%b-%Y %H:%M:%S +0000")
        if self.date_last:
            return "OK", [(f"1 (BODY[] {{{len(content)}}}".encode(), content), f' INTERNALDATE "{arrived}")'.encode()]
        return "OK", [(f'1 (INTERNALDATE "{arrived}" BODY[] {{{len(content)}}}'.encode(), content), b")"]

    def logout(self):
        self.commands.append(("logout",))


class SignInCodeTests(HubFixture):
    def setUp(self):
        """A connected mailbox, an account saved an hour ago and that account's job in progress for five minutes."""
        super().setUp()
        self.imap = FakeImap([])
        self.w.mailbox.client = self.imap
        self.w.mailbox.connect(DETAILS)
        self.run_ = self.start()
        self.begin(self.run_, self.jobs[0])
        self.call("employer_account", {**self.names(), "sign_in_url": SITE + "/login", "action": "create_account", "max_length": None})
        run = self.w.agent.runs.open_run()
        run["job_started_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.change_account(attempted_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())

    def change_account(self, **changes):
        account, = self.w.store.all("employer_account")
        self.w.store.put("employer_account", employer_key(self.w.store.get("job", self.jobs[0])), {**account, **changes})

    def names(self):
        return {"run_id": self.run_["id"], "job_id": self.jobs[0]}

    def code(self, *inbox, url=SITE + "/verify"):
        self.imap.inbox = list(inbox)
        return self.call("sign_in_code", {**self.names(), "sign_in_url": url})

    def test_newest_code_from_the_sign_in_site_is_returned_without_the_email(self):
        found = self.code((4, message("Example <no-reply@example.test>", "Your code", "Your candidate sign-in code is 111111.")),
                          (1, message("Example <no-reply@leak-me.example.test>", "Your code", "Private greeting. Your candidate sign-in code is 482913. It expires soon.")),
                          (0, message("Bank <no-reply@bank.test>", "Bank code", "Your code is 999999.")))
        self.assertEqual((found["code"], found["sender"]), ("482913", "example.test"))
        self.assertEqual(set(found), {"code", "sender", "received_at"})
        history = str(self.w.store.get("job", self.jobs[0])["history"])
        self.assertIn("sign-in code emailed by example.test", history)
        self.assertNotIn("leak-me", history)
        self.assertNotIn("482913", history)

    def test_the_mailbox_is_only_ever_read(self):
        self.code((1, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
        self.assertTrue(all(command[2] is True for command in self.imap.commands if command[0] == "select"))
        fetched = [command[2] for command in self.imap.commands if command[0] == "FETCH"]
        self.assertTrue(fetched and all("BODY.PEEK" in items for items in fetched))
        self.assertEqual({command[0] for command in self.imap.commands}, {"connect", "login", "select", "SEARCH", "FETCH", "logout"})

    def test_other_senders_are_never_opened(self):
        with self.assertRaisesRegex(ValueError, "No sign-in code"):
            self.code((1, message("no-reply@example.test.evil.test", "Code", "Your sign-in code is 482913.")))
        self.assertFalse([command for command in self.imap.commands if command[0] == "FETCH" and "HEADER" not in command[2]])

    def test_codes_from_before_the_job_or_too_old_are_ignored(self):
        for age in (6, 30):
            with self.subTest(age=age), self.assertRaisesRegex(ValueError, "No sign-in code"):
                self.code((age, message("careers@example.test", "Code", "Your sign-in code is 482913.")))

    def test_only_the_newest_messages_are_checked(self):
        others = [(4, message("News <news@other.test>", "News", "Nothing here.")) for _ in range(25)]
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        self.assertEqual(self.code(*others, good)["code"], "482913")

    def test_a_used_code_is_not_returned_again(self):
        first = (3, message("careers@example.test", "Code", "Your sign-in code is 111111."))
        self.assertEqual(self.code(first)["code"], "111111")
        with self.assertRaisesRegex(ValueError, "Wait 20 seconds"):
            self.code(first)
        self.assertEqual(self.code(first, (1, message("careers@example.test", "Code", "Your sign-in code is 222222.")))["code"], "222222")

    def test_no_code_for_an_account_or_password_changed_during_this_job(self):
        self.imap.commands.clear()
        for field in ("attempted_at", "reset_at"):
            self.change_account(**{field: datetime.now(timezone.utc).isoformat()})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "during this job"):
                self.code((0, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
            self.change_account(**{field: ""})
        self.assertEqual(self.imap.commands, [])

    def test_unrelated_newer_mail_does_not_hide_the_code(self):
        good = (2, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        for index, text in enumerate(("New jobs near zip code 95112.", "Job code: 48213", "Read our code of conduct.")):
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

    def test_a_disconnect_or_quit_during_the_lookup_keeps_the_code_back(self):
        good = (1, message("careers@example.test", "Code", "Your sign-in code is 482913."))
        self.imap.during["SEARCH"] = lambda: self.w.mailbox.disconnect({})
        with self.assertRaisesRegex(ValueError, "changed the email connection"):
            self.code(good)
        self.w.mailbox.connect(DETAILS)
        self.imap.during["SEARCH"] = self.w.agent.quit
        with self.assertRaises(InterruptedError):
            self.code(good)

    def test_a_slow_server_ends_the_lookup_before_the_next_step(self):
        self.imap.commands.clear()
        with patch("applydesk.mailbox.LOOKUP_TIME", -1), self.assertRaisesRegex(ValueError, "too slow"):
            self.code()
        self.assertEqual([command[0] for command in self.imap.commands], ["connect", "logout"])

    def test_begin_job_records_when_the_job_started(self):
        self.finish(self.run_, self.jobs[0])
        self.w.agent.runs.open_run().pop("job_started_at")
        self.begin(self.run_, self.jobs[1])
        started = datetime.fromisoformat(self.w.agent.runs.open_run()["job_started_at"])
        self.assertLess(datetime.now(timezone.utc) - started, timedelta(minutes=1))

    def test_codes_with_another_purpose_stay_with_the_user(self):
        for text in ("Enter this code to confirm you are not a robot: 482913",
                     "Copy this code into the security code field on your application: 482913. Then resubmit your application.",
                     "Use code 482913 to reset your password.", "Use code 482913 to activate your new account."):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Ask the user"):
                self.code((1, message("careers@example.test", "Your code", text)))
        with self.assertRaisesRegex(ValueError, "one clear code"):
            self.code((1, message("careers@example.test", "Codes", "Your sign-in code is 482913. Your other code is 771204.")))

    def test_warnings_and_signatures_do_not_change_a_codes_purpose(self):
        text = "Your sign-in code is 482913. If this wasn't you, please reset your password. Example Human Resources"
        self.assertEqual(self.code((1, message("careers@example.test", "Your code", text)))["code"], "482913")

    def test_no_code_is_given_after_submit(self):
        self.reserve(self.run_, self.jobs[0])
        self.imap.commands.clear()
        with self.assertRaisesRegex(ValueError, "Ask the user to enter it"):
            self.code((1, message("careers@example.test", "Code", "Your security code: A1B2C3D4")))
        self.record(self.run_, self.jobs[0], "not_sent", "Enter the verification code we emailed you.")
        with self.assertRaisesRegex(ValueError, "Ask the user to enter it"):
            self.code((1, message("careers@example.test", "Code", "Your sign-in code is 482913.")))
        self.assertEqual(self.imap.commands, [])

    def test_personal_account_mail_from_the_same_company_is_not_used(self):
        for text in ("Your sign-in code is 482913.", "Your sign-in code is 482913. This message was sent to alex.jobs@example.test.",
                     "Your sign-in code is 482913\n\nWe are hiring! See careers.", "Your sign-in code is 482913\nCareers | Privacy | Help",
                     "Your sign-in code is 482913. Example staff and recruiters never ask for this code."):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "not clearly for this employer"):
                self.code((1, message("no-reply@accounts.example.test", "Account security", text)))

    def test_malformed_mail_and_other_reply_orders_do_not_hide_a_good_code(self):
        good = message("careers@example.test", "Code", "Your sign-in code is 482913.")
        broken = [b'From: "\r\nSubject: x\r\n\r\nhi', b"\xff\xfe", b'From: careers@example.test\r\nSubject: =?bad?q?x\r\nContent-Type: text/plain; charset=nope\r\n\r\ncode 1234',
                  b"From: careers@example.test\r\nSubject: =?utf-8?b?a?=\r\n\r\ncode 1234"]
        self.assertEqual(self.code((2, good), *((1, item) for item in broken))["code"], "482913")
        self.imap.date_last = True
        self.assertEqual(self.code((1, good))["code"], "482913")

    def test_only_the_saved_account_of_the_job_in_progress_gets_a_code(self):
        self.imap.commands.clear()
        for data in ({"url": "https://other.example.test/login"}, {"url": "http://careers.example.test"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.code(**data)
        with self.assertRaises(ValueError):
            self.call("sign_in_code", {**self.names(), "job_id": self.jobs[1], "sign_in_url": SITE})
        self.assertEqual(self.imap.commands, [])
        self.w.mailbox.disconnect({})
        with self.assertRaisesRegex(ValueError, "No mailbox is connected"):
            self.code()


class MailServerTests(unittest.TestCase):
    def test_mail_servers_must_be_public(self):
        for name in ("localhost", "127.0.0.1", "[::1]", "imap", "imap.example.com:25", "imap.example.com/x", "imap .example.com"):
            with self.subTest(name=name), patch("socket.getaddrinfo") as lookup, self.assertRaises(ValueError):
                mail_server(name)
            lookup.assert_not_called()
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.9", "169.254.169.254", "::1", "fe80::1"):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, "public internet"), \
                    patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("93.184.216.34", 993)), (0, 0, 0, "", (address, 993))]):
                mail_server("imap.example.com")
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("93.184.216.34", 993))]):
            self.assertEqual(mail_server(" IMAP.Example.com "), "imap.example.com")

    def test_a_proxys_placeholder_address_is_accepted_only_for_built_in_providers(self):
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("198.18.0.9", 993))]), patch("imaplib.IMAP4_SSL") as connection:
            _client("imap.gmail.com")
            with self.assertRaisesRegex(ValueError, "public internet"):
                _client("imap.example.com")
        self.assertEqual([call.args for call in connection.call_args_list], [("imap.gmail.com", 993)])


class MailboxPageTests(AgentServerFixture):
    def request(self, method, path, data=None, **headers):
        return self.window(method, "/api/" + path, data, **headers)

    def test_connecting_checks_the_sign_in_first_and_never_returns_the_password(self):
        imap = self.workspace.mailbox.client = FakeImap([])
        imap.refuse = True
        status, value = self.request("POST", "mailbox/connect", DETAILS)
        self.assertEqual(status, 400)
        self.assertIn("app password", value["error"])
        self.assertNotIn(DETAILS["password"], value["error"])
        self.assertEqual(self.workspace.state()["mailbox"], {"connected": False, "address": ""})
        self.assertIsNone(self.workspace.secrets.get(SECRET))
        imap.refuse = False
        self.assertEqual(self.request("POST", "mailbox/connect", DETAILS), (200, {"connected": True}))
        self.assertEqual(self.workspace.state()["mailbox"], {"connected": True, "address": DETAILS["address"]})
        self.assertNotIn(DETAILS["password"], json.dumps(self.workspace.state()))
        self.assertEqual(self.workspace.secrets.get(SECRET), DETAILS["password"])
        self.assertEqual(self.request("POST", "mailbox/disconnect", {}), (200, {"connected": False}))
        self.assertIsNone(self.workspace.secrets.get(SECRET))

    def test_only_the_latest_choice_is_saved(self):
        imap = self.workspace.mailbox.client = FakeImap([])
        imap.during["select"] = lambda: self.workspace.mailbox.disconnect({})
        self.assertIn("changed again", self.request("POST", "mailbox/connect", DETAILS)[1]["error"])
        imap.during["select"] = lambda: self.workspace.mailbox.connect({**DETAILS, "provider": "icloud", "password": "second"})
        self.assertEqual(self.request("POST", "mailbox/connect", DETAILS)[0], 400)
        self.assertEqual(self.workspace.store.get("mailbox", "main")["server"], "imap.mail.me.com")
        self.assertEqual(self.workspace.secrets.get(SECRET), "second")

    def test_a_slow_mail_server_does_not_block_the_app(self):
        imap, waiting, answer = FakeImap([]), threading.Event(), threading.Event()
        self.workspace.mailbox.client = imap
        imap.during["select"] = lambda: (waiting.set(), answer.wait(10))
        connecting = threading.Thread(target=self.request, args=("POST", "mailbox/connect", DETAILS))
        connecting.start()
        self.addCleanup(connecting.join)
        self.addCleanup(answer.set)
        self.assertTrue(waiting.wait(5))
        self.assertEqual(self.request("POST", "writing-style", {"text": "Be direct."})[0], 200)

    def test_an_app_password_pasted_with_non_breaking_spaces_works(self):
        self.workspace.mailbox.client = FakeImap([])
        self.assertEqual(self.request("POST", "mailbox/connect", {**DETAILS, "password": "abcd\u00a0efgh\u00a0ijkl"})[0], 200)
        self.assertEqual(self.workspace.secrets.get(SECRET), "abcd efgh ijkl")

    def test_invalid_details_never_reach_a_server(self):
        imap = self.workspace.mailbox.client = FakeImap([])
        for change in ({"address": ""}, {"address": "a b@example.test"}, {"password": " "}, {"password": "line\r\nbreak"}, {"provider": "other", "server": "localhost"}, {"password": 5}):
            with self.subTest(change=change):
                self.assertEqual(self.request("POST", "mailbox/connect", {**DETAILS, **change})[0], 400)
        self.assertEqual(imap.commands, [])
        self.assertEqual(self.request("POST", "mailbox/connect", DETAILS, Cookie="")[0], 403)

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
