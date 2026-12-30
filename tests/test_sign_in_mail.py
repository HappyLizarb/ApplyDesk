"""One email is decoded into the subject and text a person would read; nothing here judges what a message is for."""

import time
import unittest
from email.message import EmailMessage

from applydesk.sign_in_mail import MAX_LABEL, MAX_TEXT, MAX_TYPE, Buttons, clean, header_words, message_links, message_parts, readable_text, sender_domain

SITE = "https://careers.example.test"
VERIFY = SITE + "/verify-email?token=synthetic"
MAGIC = SITE + "/auth/magic?token=synthetic&lang=en"


def mail(plain=None, html=None, subject="Example Careers"):
    """A message with a plain version, an HTML version, or both."""
    message = EmailMessage()
    message["Subject"] = subject
    if plain is not None:
        message.set_content(plain)
    if html is not None:
        message.add_alternative(html, subtype="html") if plain is not None else message.set_content(html, subtype="html")
    return message


def read(message):
    """The subject and text of a message, in the order the app reads them."""
    subject, parts = message_parts(message.as_bytes())
    page = Buttons()
    page.feed(parts.get("text/html", ""))
    page.close()
    return subject, *readable_text(parts.get("text/plain", ""), "".join(page.text) if "text/html" in parts else None)


class SignInMailTests(unittest.TestCase):
    def test_a_plain_message_is_read_as_paragraphs(self):
        text = "Hi Alex,\r\nyour verification code\r\nis 482913.\r\n\r\n   \r\nIt expires in\n10 minutes.\n\n\nExample Co"
        self.assertEqual(read(mail(text)), ("Example Careers", "Hi Alex, your verification code is 482913.\nIt expires in 10 minutes.\nExample Co", ""))

    def test_html_only_mail_hides_styles_scripts_and_tags(self):
        html = ("<html><head><title>Hidden title</title><style>.a{color:#123456}</style></head><body><script>var hidden = 1;</script>"
                "<p>Your code is&nbsp;<b>482913</b></p><table><tr><td>Example Co</td><td>Careers</td></tr></table></body></html>")
        self.assertEqual(read(mail(html=html)), ("Example Careers", "Your code is 482913\nExample Co\nCareers", ""))

    def test_the_html_version_is_shown_and_a_plain_version_that_repeats_it_is_left_out(self):
        plain = "Hi Alex,\n\nYour sign-in code is 482913.\n\nVerify here: https://careers.example.test/verify?token=synthetic\n\nExample Co"
        html = '<p>Hi Alex,</p><p>Your sign-in code is <b>482913</b>.</p><p><a href="https://careers.example.test/verify?token=synthetic">Verify here</a></p><p>Example Co, 1200 Main Street</p>'
        self.assertEqual(read(mail(plain, html))[1:], ("Hi Alex,\nYour sign-in code is 482913.\nVerify here\nExample Co, 1200 Main Street", ""))

    def test_a_plain_version_that_says_something_else_is_shown_as_well(self):
        """The plain version can be only a notice, or the only place that holds the code; the agent sees which."""
        notice = mail("This message needs an HTML mail program.", "<p>Your sign-in code is <b>482913</b></p>")
        self.assertEqual(read(notice)[1:], ("Your sign-in code is 482913", "This message needs an HTML mail program."))
        code = mail("Use this sign-in code: 123456.", '<a href="https://careers.example.test/auth/magic">Sign in</a>')
        self.assertEqual(read(code)[1:], ("Sign in", "Use this sign-in code: 123456."))
        # A single code that only the plain version holds is enough, however much else the two share.
        shared = "Thanks for applying to Example Co. Enter the code on the sign-in page to continue your application."
        self.assertEqual(read(mail(shared + " Code 482913.", f"<p>{shared}</p><img src='cid:code'>"))[2], shared + " Code 482913.")
        self.assertEqual(read(mail("", "<p>Only the page</p>"))[1:], ("Only the page", ""))
        self.assertEqual(read(mail("Only the text", "<img src='cid:picture'>"))[1:], ("Only the text", ""))

    def test_attachments_and_forwarded_messages_are_not_read(self):
        message = mail("Your application status")
        message.add_attachment(mail("Attached code 482913").as_bytes(), maintype="text", subtype="plain", filename="code.txt")
        message.add_attachment(mail("Forwarded code 771204"))
        self.assertEqual(read(message), ("Example Careers", "Your application status", ""))

    def test_a_subject_is_decoded_and_bounded(self):
        folded = b"Subject: =?utf-8?b?Vm90cmUgY29kZSBkZSB2w6lyaWZpY2F0aW9u?=\r\n  and   more\r\n\r\nText"
        self.assertEqual(message_parts(folded)[0], "Votre code de vérification and more")
        self.assertLessEqual(len(read(mail("x", subject="word " * 400))[0]), 1000)
        self.assertEqual(message_parts(b"\r\nNo headers at all")[0], "")

    def test_a_charset_or_a_subject_that_cannot_be_decoded_does_not_lose_the_text(self):
        """The code and the links are plain ASCII, so they are shown even when the rest cannot be."""
        start = b"From: careers@example.test\r\nSubject: Code\r\nContent-Type: text/plain; charset="
        for charset in (b"windows-874", b"iso-8859-8-i", b"x-gbk", b"nope", b"zlib", b"undefined", b"unicode-escape", b'"a\x00b"'):
            with self.subTest(charset=charset):
                self.assertEqual(message_parts(start + charset + b"\r\n\r\nYour code is 482913 \\u0041.")[1], {"text/plain": "Your code is 482913 \\u0041."})
        self.assertEqual(message_parts(start + b"gbk\r\n\r\n" + "验证码 482913".encode("gbk"))[1], {"text/plain": "验证码 482913"})
        # Names that mail uses and Python does not know are read under the name it does know.
        for charset, text in (("x-gbk", "验证码 482913"), ("windows-874", "รหัส 482913"), ("iso-8859-8-i", "קוד 482913"), ("X-SJIS", "確認コード 482913")):
            codec = {"x-gbk": "gbk", "windows-874": "cp874", "iso-8859-8-i": "iso-8859-8", "X-SJIS": "shift_jis"}[charset]
            with self.subTest(charset=charset):
                self.assertEqual(message_parts(start + charset.encode() + b"\r\n\r\n" + text.encode(codec))[1], {"text/plain": text})
        for subject in ("=?windows-874?B?4LiC?= code", "=?utf-8?b?a?= code", "=?bad?q?x code"):
            with self.subTest(subject=subject):
                self.assertEqual(message_parts(b"Subject: " + subject.encode() + b"\r\n\r\nYour code is 482913."), (subject, {"text/plain": "Your code is 482913."}))
                self.assertEqual(header_words(subject), subject)
        self.assertEqual(header_words("=?utf-8?b?Vm90cmUgY29kZQ==?="), "Votre code")

    def test_a_message_built_to_be_slow_is_refused_or_read_at_once(self):
        """Any sender's mail is read now, so one message must not be able to use up the time for the others."""
        started = time.monotonic()
        slow_type = b"Content-Type: text/plain; a=\"" + b";" * 190000
        for raw in (b"Subject: x\r\n" + slow_type + b"\r\n\r\nhi", b"Subject: x\r\ncontent-TYPE: text/plain;\r\n\t" + b";" * 190000 + b"\r\n\r\nhi",
                    b"Content-Type: multipart/mixed; boundary=B\r\n\r\n--B\r" + slow_type + b"\r\rhi\r--B--\r",
                    b"Content-Type: multipart/mixed; boundary=B\n\n--B\n" + slow_type + b"\n\nhi\n--B--\n"):
            with self.subTest(raw=raw[:60]), self.assertRaisesRegex(ValueError, "Content-Type header of this size"):
                message_parts(raw)
        ordinary = b'Content-Type: multipart/alternative;\r\n boundary="' + b"b" * 60 + b'"; charset=utf-8; name="' + b"n" * (MAX_TYPE - 200) + b'"\r\n\r\nhi'
        self.assertEqual(message_parts(ordinary), ("", {}))
        for charset in (b"punycode", b"idna", b"raw-unicode-escape"):
            body = b"a." * 95000
            self.assertEqual(message_parts(b"Content-Type: text/plain; charset=" + charset + b"\r\n\r\n" + body)[1], {"text/plain": body.decode()})
        self.assertLess(time.monotonic() - started, 2)

    def test_characters_that_do_not_show_cannot_hide_or_reorder_the_text(self):
        hidden = "Your\u200b co\u200cde\u202e is\u00a0482913\x00\x07."
        self.assertEqual(read(mail(hidden))[1], "Your co de is 482913 .")
        self.assertEqual(read(mail(html=f"<p>{hidden}</p>"))[1], "Your co de is 482913 .")
        self.assertEqual(clean(" Verify\u202e my\n\temail\x00 "), "Verify my email")

    def test_only_the_start_of_a_long_text_is_kept(self):
        subject, text, other = read(mail("word " * 10000, "<p>" + "page " * 10000 + "</p>"))
        self.assertEqual((len(text), len(other)), (MAX_TEXT, MAX_TEXT))

    def test_large_hostile_html_is_read_quickly(self):
        started = time.monotonic()
        for html in ("<style " * 28000, "<a href=" * 20000, "<p>" * 60000, "<a href='https://example.test/'>x" * 6000):
            read(mail(html=html))
        self.assertLess(time.monotonic() - started, 4)

    def test_the_registered_domain_of_a_sender_is_named_for_the_history(self):
        for sender, domain in (("acme@myworkday.com", "myworkday.com"), ("jobs@mail.example.co.uk", "example.co.uk"),
                               ("no-reply@us.greenhouse-mail.io", "greenhouse-mail.io"), ("a@b@careers.EXAMPLE.com.", "example.com"), ("", "")):
            with self.subTest(sender=sender):
                self.assertEqual(sender_domain(sender), domain)


def links(plain="", html=""):
    """The links of a message with these two versions, in the order the app reads them."""
    page = Buttons()
    page.feed(html)
    page.close()
    return message_links(page.buttons, plain)


class SignInLinkTests(unittest.TestCase):
    def test_a_button_is_listed_with_its_own_words_and_its_exact_address(self):
        """Labels split across inline tags are joined. HTML entities are decoded once."""
        html = ('<a href="https://example.test/privacy">Privacy policy</a>'
                f'<a href="{MAGIC.replace("&", "&amp;")}"><strong>Sign</strong> in</a>')
        self.assertEqual(links(html=html), [("Privacy policy", "https://example.test/privacy"), ("Sign in", MAGIC)])
        signed = SITE + "/en-US/External/verifyEmail/a%2Bb%3D?sig=%2F%252F"
        self.assertEqual(links(html=f'<a href="\n {signed} ">Verify</a>'), [("Verify", signed)])

    def test_a_plain_link_is_labelled_by_the_words_before_it(self):
        self.assertEqual(links("Verify your email: " + VERIFY), [("Verify your email", VERIFY)])
        self.assertEqual(links("Activate your account:\n\n<" + VERIFY + ">"), [("Activate your account", VERIFY)])
        self.assertEqual(links("Please log in:\n" + MAGIC + ".\nThanks"), [("Please log in", MAGIC)])
        self.assertEqual(links(f"Confirm here {VERIFY} or {VERIFY}2 (help: https://example.test/help)."),
                         [("Confirm here", VERIFY), ("Confirm here", VERIFY + "2"), ("help", "https://example.test/help")])

    def test_identical_alternatives_count_once_and_the_buttons_label_wins(self):
        html = f'<a href="{MAGIC.replace("&", "&amp;")}">Sign in</a>'
        for plain in ("", "Open this email in an HTML reader.", "Your magic link:\n" + MAGIC):
            with self.subTest(plain=plain):
                self.assertEqual(links(plain, html), [("Sign in", MAGIC)])
        self.assertEqual(links("Your magic link:\n" + MAGIC, f'<a href="{MAGIC.replace("&", "&amp;")}"><img src="cid:button"></a>'), [("Your magic link", MAGIC)])
        self.assertEqual(links("Verify: " + VERIFY, f'<a href="{VERIFY}2">Verify</a>'), [("Verify", VERIFY + "2"), ("Verify", VERIFY)])

    def test_a_label_never_shows_an_address_of_its_own(self):
        """A link can be written to look like another one; only the address it really opens is listed."""
        html = f'<a href="https://login.example.invalid/steal">{SITE}/login</a><a href="{VERIFY}">Go to {SITE} now</a>'
        self.assertEqual(links(html=html), [("", "https://login.example.invalid/steal"), ("Go to now", VERIFY)])

    def test_only_web_addresses_are_listed(self):
        html = "".join(f'<a href="{href}">Open</a>' for href in (
            "mailto:verify@example.test", "tel:+14155550100", "javascript:void(0)", "data:text/html,x", "file:///tmp/x", "#top",
            "/verify-email?token=synthetic", "careers.example.test/verify", "ftp://example.test/x", ""))
        html += '<a>No address</a><a href="https://example.test/a" href="https://example.test/b">Two addresses</a><a href="HTTP://example.test/plain">Open</a>'
        self.assertEqual(links("Write to verify@example.test or call 415 555 0100.", html), [("Open", "HTTP://example.test/plain")])

    def test_labels_are_bounded_and_hold_only_what_shows(self):
        self.assertEqual(links(html=f'<a href="{VERIFY}">Verify\u202e my\u200b\n email\x00</a>'), [("Verify my email", VERIFY)])
        long, = links(html=f'<a href="{VERIFY}">Verify my email {"and more " * 100}</a>')
        self.assertEqual((len(long[0]), long[0][:15]), (MAX_LABEL, "Verify my email"))
        # The words that lead up to a plain link end with what it is for.
        plain, = links("word " * 100 + "To finish, verify your email: " + VERIFY)
        self.assertTrue(len(plain[0]) <= MAX_LABEL and plain[0].endswith("To finish, verify your email"))

    def test_a_link_that_is_never_closed_is_still_listed(self):
        """Mail is often written carelessly, and a link left out in silence is one the agent cannot ask about."""
        html = f'<p><a href="{VERIFY}">Verify your email<a href="{MAGIC.replace("&", "&amp;")}">Sign in</a> or <a href="https://example.test/help">get help</p>'
        self.assertEqual(links(html=html), [("Verify your email", VERIFY), ("Sign in", MAGIC), ("get help", "https://example.test/help")])

    def test_a_links_words_do_not_run_into_the_text_beside_it(self):
        page = Buttons()
        page.feed(f'<p>Your code is <b>482913</b><a href="{VERIFY}">Verify</a><a href="{MAGIC}">Sign in</a>now</p>')
        page.close()
        self.assertEqual(" ".join("".join(page.text).split()), "Your code is 482913 Verify Sign in now")
