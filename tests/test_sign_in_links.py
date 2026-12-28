"""Synthetic account verification emails. No browser or mailbox connection is used."""

import unittest
from email.message import EmailMessage

from applydesk.sign_in_links import MANUAL, choose_link, message_with_links
from applydesk.sign_in_mail import message_text

SITE = "https://careers.example.test"
VERIFY = SITE + "/verify-email?token=synthetic"
MAGIC = SITE + "/auth/magic?token=synthetic&lang=en"


def mail(plain="", html="", subject="Example Careers"):
    """Create MIME alternatives as sent by a fictional recruiting portal."""
    message = EmailMessage()
    message["Subject"] = subject
    message.set_content(plain)
    if html:
        message.add_alternative(html, subtype="html")
    return message


def select(message, purpose="confirm_email", origin=SITE):
    """Parse and check a synthetic email in the order used by the app."""
    decoded = message_with_links(message.as_bytes())
    if decoded:
        return choose_link(*decoded, origin, purpose)
    return None


class SignInLinkTests(unittest.TestCase):
    def test_nested_buttons_and_plain_alternatives_match_the_exact_signed_url(self):
        """Identical alternatives count once. HTML entities are decoded once."""
        html = ('<a href="https://example.test/privacy">Privacy policy</a>'
                f'<a href="{MAGIC.replace("&", "&amp;")}"><strong>Sign</strong> in</a>')
        for plain in ("", "Open this email in an HTML reader.", "Your magic link:\n" + MAGIC):
            self.assertEqual(select(mail(plain, html), "sign_in"), MAGIC)
        confirm = mail(html=f'<a href="{VERIFY}"><span>Confirm my email</span></a>')
        self.assertEqual(select(confirm), VERIFY)

    def test_plain_confirmation_and_tenant_routes(self):
        """Keep signed URLs intact and allow account confirmation on an exact tenant origin."""
        site = "https://example.wd5.myworkdayjobs.com"
        url = site + "/en-US/External/verifyEmail/a%2Bb%3D"
        self.assertEqual(select(mail("Verify your email: " + VERIFY)), VERIFY)
        self.assertEqual(select(mail("Activate your account:\n\n<" + url + ">"), origin=site), url)
        self.assertEqual(select(mail("Please log in:\n" + MAGIC), "sign_in"), MAGIC)

    def test_different_labels_and_destinations_are_not_interchangeable(self):
        """A single purpose must match the current request even if the origin is right."""
        with self.assertRaises(ValueError):
            select(mail("Sign in: " + MAGIC))
        with self.assertRaises(ValueError):
            select(mail("Confirm your email: " + VERIFY), "sign_in")
        with self.assertRaises(ValueError):
            select(mail("Confirm your email: " + VERIFY), "reset_password")
        with self.assertRaises(ValueError):
            select(mail("Confirm your email: " + VERIFY, f'<a href="{VERIFY}2">Verify email</a>'))
        with self.assertRaises(ValueError):
            select(mail("Confirm email: " + MAGIC))
        with self.assertRaises(ValueError):
            select(mail("Sign in: " + VERIFY), "sign_in")
        for divider in (" or ", "\n\n"):
            with self.subTest(divider=divider), self.assertRaises(ValueError):
                select(mail(f"Verify your email: {VERIFY}{divider}{VERIFY}2"))
        with self.assertRaises(ValueError):
            select(mail("Verify your email: " + VERIFY + "\n" + "x" * 20_001))

    def test_non_account_actions_are_left_to_the_user(self):
        """A sign-in button cannot authorize a second action described in the email."""
        for subject in ("Reset password", "Update your email", "Sign your offer", "Account recovery", "Withdraw application",
                        "Complete purchase", "Sign the agreement", "Submit your application", "Confirm deletion"):
            with self.subTest(subject=subject), self.assertRaises(ValueError) as error:
                select(mail("Sign in: " + MAGIC, subject=subject), "sign_in")
            self.assertEqual(str(error.exception), MANUAL)

    def test_malformed_or_untrusted_links_never_appear_in_errors(self):
        """Only an exact HTTPS destination with an ordinary account route is eligible."""
        for url in (
            "http://careers.example.test/verify", "https://example.test/verify", "https://other.careers.example.test/verify",
            "https://careers.example.test:8443/verify", "https://user@careers.example.test/verify",
            "https://[malformed/verify", "https://careers.example.test:123456/verify", "mailto:verify@example.test",
            SITE + "/verify?to=https%253A%252F%252Fexample.test", SITE + "/verify?next=/terms",
            SITE + "/verify?redirect_uri=away", SITE + "/verify/../account", SITE + "/verify%0Aemail",
            SITE + "/verify#//other.example", SITE + "/verify\\reset", SITE + "/password/reset?mode=verify",
            SITE + "/confirm/withdraw", SITE + "/payment/verify", SITE + "/login/delete", SITE + "/offers/accept",
            SITE + "/help", SITE + "/verify?text=" + "x" * 4096,
        ):
            with self.subTest(url=url), self.assertRaises(ValueError) as error:
                select(mail(html=f'<a href="{url}">Confirm email</a>'))
            self.assertEqual(str(error.exception), MANUAL)

    def test_local_addresses_are_rejected_even_if_the_origin_matches(self):
        """A reported browser origin must not make a local destination eligible."""
        for host in ("127.0.0.1", "[::1]", "localhost", "site.local", "example.localhost", "example.internal"):
            origin = "https://" + host
            with self.subTest(host=host), self.assertRaises(ValueError):
                select(mail("Verify your email: " + origin + "/verify"), origin=origin)

    def test_unrelated_mail_attachments_and_forged_mail_are_ignored(self):
        """No action on generic buttons, forwarded emails, attachments or mail marked as forged."""
        self.assertIsNone(select(mail("Help: " + VERIFY, f'<a href="{VERIFY}">Click here</a>')))
        attached = mail("Your application status")
        attached.add_attachment(mail("Verify your email: " + VERIFY))
        self.assertIsNone(select(attached))
        forged = mail("Confirm email: " + VERIFY)
        forged["Authentication-Results"] = "mx.example.test; dmarc=fail"
        self.assertIsNone(message_with_links(forged.as_bytes()))

    def test_code_lookup_keeps_its_plain_text_contract(self):
        """An alternate button may be used without changing the existing code reader."""
        plain = "Use this sign-in code: 123456."
        data = mail(plain, f'<a href="{MAGIC}">Sign in</a>')
        self.assertEqual(message_text(data.as_bytes()), ("Example Careers", plain))
        self.assertEqual(select(data, "sign_in"), MAGIC)
