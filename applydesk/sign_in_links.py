"""The web links in one email, each with the words that label it. Nothing here opens, fetches or judges a link."""

import re

from .sign_in_mail import WEB_ADDRESS, PageText, clean

MAX_LABEL = 120  # Characters kept of the words that label a link.


class Buttons(PageText):
    """Collect the text inside each anchor, including labels split across inline tags."""

    def __init__(self):
        super().__init__()
        self.buttons = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        """Keep the actual href separate from visible text, with no evaluation of scripts or styles."""
        super().handle_starttag(tag, attrs)
        if tag == "a" and not self.hidden:
            self._finish()  # A link that was never closed ends where the next one begins.
            hrefs = [value for key, value in attrs if key == "href"]
            self.text.append(" ")  # A link's words never run into the words or the code beside it.
            self.anchor = (len(self.text), hrefs[0] if len(hrefs) == 1 else None)

    def handle_endtag(self, tag):
        """A label belongs only to its own link, never to the next button or footer."""
        super().handle_endtag(tag)
        if tag == "a":
            self._finish()

    def close(self):
        super().close()
        self._finish()

    def _finish(self):
        if self.anchor is not None:
            start, href = self.anchor
            self.buttons.append((" ".join("".join(self.text[start:]).split()), href))
            self.text.append(" ")
            self.anchor = None


def _plain_links(text):
    """Use the words immediately before a plain link, on the same or preceding line."""
    previous = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        end, action_label = 0, ""
        for found in WEB_ADDRESS.finditer(line):
            label = line[end:found.start()].strip(" <([:>,;")
            if end and label.casefold() in {"", "or", "and"}:
                label = action_label
            action_label = label or previous.strip(" <([:>,;")
            yield action_label, found.group().rstrip(".,;)]")
            end = found.end()
        # Avoid rescanning a long paragraph for every subsequent line of bare URLs.
        previous = (action_label if end else line)[-256:]


def message_links(buttons, plain):
    """Each web address in the mail once, in reading order, as (label, address).

    A button's address is the one the mail gives, byte for byte. An address in plain text is read to the end of its
    line, without the punctuation that ends a sentence. A label never shows an address of its own, because a link
    can be written to look like another one.
    """
    found = {}
    # A button's label starts with what it does; the words that lead up to a plain link end with it.
    for links, kept in ((buttons, slice(None, MAX_LABEL)), (_plain_links(plain), slice(-MAX_LABEL, None))):
        for label, href in links:
            href = (href or "").strip()
            if not re.match(r"https?://", href, re.I):
                continue  # A mail or telephone link, a place in the same page, or a script.
            label = clean(WEB_ADDRESS.sub(" ", label))[kept].strip()
            found[href] = found.get(href) or label  # Identical alternatives count once.
    return [(label, href) for href, label in found.items()]
