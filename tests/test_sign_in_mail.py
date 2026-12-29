"""One email is decoded into the subject and text a person would read; nothing here judges what a message is for."""

import time
import unittest
from email.message import EmailMessage

from applydesk.sign_in_links import Buttons
from applydesk.sign_in_mail import MAX_TEXT, MAX_TYPE, clean, header_words, message_parts, readable_text, sender_domain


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


if __name__ == "__main__":
    unittest.main()
