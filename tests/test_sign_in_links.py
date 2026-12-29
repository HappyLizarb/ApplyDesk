"""The links of one email are listed with the words that label them. Nothing is opened, and no mailbox is used."""

import unittest

from applydesk.sign_in_links import MAX_LABEL, Buttons, message_links

SITE = "https://careers.example.test"
VERIFY = SITE + "/verify-email?token=synthetic"
MAGIC = SITE + "/auth/magic?token=synthetic&lang=en"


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


if __name__ == "__main__":
    unittest.main()
