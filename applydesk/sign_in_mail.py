"""Decode one email into what a person would read of it: its subject, its text and its web links, each with the words that label it.

The agent reads the result during a job in progress. Nothing here decides who a message is from or what it is for,
and nothing here opens, fetches or judges a link.
"""

import codecs
import email
import email.errors
import email.header
import email.policy
import re
from html.parser import HTMLParser

MAX_TEXT = 20_000  # Characters kept of one version of a message's text.
MAX_TYPE = 4000  # Bytes of one Content-Type header. Python takes seconds to pick a much longer one apart.
CONTENT_TYPE = re.compile(rb"(?:^|[\r\n])content-type:[^\r\n]*(?:(?:\r\n|\r|\n)[ \t][^\r\n]*)*", re.I)
# Encodings that are slow on a long text or that no mail is written in. Such a part is read as UTF-8.
UNFIT = {"punycode", "idna", "unicode_escape", "raw_unicode_escape", "undefined"}
SECOND_LEVEL = {"ac", "co", "com", "edu", "gov", "net", "org"}  # As in example.co.uk.
BLOCKS = {"address", "br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "p", "table", "td", "th", "tr"}
WEB_ADDRESS = re.compile(r"""https?://[^\s<>"']+""", re.I)
MAX_LABEL = 120  # Characters kept of the words that label a link.


def message_parts(content):
    """Decode the subject and inline mail alternatives, skipping attachments and forwarded messages."""
    if any(len(found.group()) > MAX_TYPE for found in CONTENT_TYPE.finditer(content)):
        raise ValueError("A message with a Content-Type header of this size is not taken apart.")
    # The compatibility parser handles malformed headers without expensive normalization.
    message = email.message_from_bytes(content, policy=email.policy.compat32)
    subject = header_words(str(message["subject"] or ""))
    parts = {}
    remaining = [message]
    while remaining:
        part = remaining.pop()
        kind = part.get_content_type()
        if part.get_content_disposition() == "attachment":
            continue
        if kind.startswith("multipart/") and part.is_multipart():
            remaining.extend(reversed(part.get_payload()))
        elif kind in {"text/plain", "text/html"} and kind not in parts:
            try:
                parts[kind] = _decoded(part.get_payload(decode=True), part.get_content_charset())
            except (LookupError, UnicodeError, ValueError, AttributeError):
                continue
    return " ".join(subject.split()), parts


def header_words(value):
    """A header's words as written for people. Words in an encoding that cannot be read stay as they were sent."""
    value = value[:1000]
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except (LookupError, ValueError, AttributeError, TypeError, email.errors.MessageError):
        return value


def _decoded(data, charset):
    """A part's text. A charset that Python does not know is read as UTF-8, which still shows a code or a link."""
    codec = "utf_8"
    # Mail also names charsets as x-gbk, windows-874 or iso-8859-8-i, which Python knows under other names.
    for name in (charset, re.sub(r"^x-|-[ei]$", "", charset or ""), re.sub(r"^windows-", "cp", charset or "")):
        try:
            codec = codecs.lookup(name or "utf-8").name.replace("-", "_")
            break
        except (LookupError, ValueError, TypeError):
            continue
    try:
        return data.decode("utf_8" if codec in UNFIT else codec, "replace")
    except (LookupError, UnicodeError, ValueError):  # As for a codec that does not turn bytes into text.
        return data.decode("utf_8", "replace")


def readable_text(plain, page):
    """The text a mail program shows, and the plain version too when that says something the shown one does not.

    page is the text of the HTML version, or None for a message without one. The plain version can be empty, only a
    notice, or the only place that holds a code, so it is never dropped unless the HTML version repeats it.
    """
    plain, shown = _paragraphs(plain), _paragraphs(page or "")
    if not shown:
        return plain, ""
    words = _words(WEB_ADDRESS.sub(" ", plain))
    new = words - _words(shown)
    differs = len(new) > len(words) // 5 or any(character.isdigit() for word in new for character in word)
    return shown, plain if differs else ""


def clean(text):
    """One line as a person sees it: characters that do not show become spaces, and each run of space becomes one."""
    return " ".join(_visible(text).split())


def _visible(text):
    """Zero-width characters, direction marks and control characters would only hide or reorder what the agent reads."""
    return "".join(character if character.isprintable() or character in "\t\n\r" else " " for character in text)


def _paragraphs(text):
    """Join wrapped lines, so that a line end always means the end of a paragraph."""
    text = _visible(text).replace("\r\n", "\n")
    return "\n".join(filter(None, (" ".join(part.split()) for part in re.split(r"\n[^\S\n]*\n", text))))[:MAX_TEXT]


def _words(text):
    return set(re.findall(r"\w+", text.casefold()))


class Buttons(HTMLParser):
    """The text of an HTML message without its styles, scripts and title, and the words and address of each link."""

    def __init__(self):
        super().__init__()
        self.text, self.hidden, self.buttons, self.anchor = [], None, [], None

    def handle_starttag(self, tag, attrs):
        """Keep the actual href separate from visible text, with no evaluation of scripts or styles."""
        if tag in {"style", "script", "title"}:
            self.hidden = tag
        elif tag in BLOCKS:
            self.text.append("\n\n")
        if tag == "a" and not self.hidden:
            self._finish()  # A link that was never closed ends where the next one begins.
            hrefs = [value for key, value in attrs if key == "href"]
            self.text.append(" ")  # A link's words never run into the words or the code beside it.
            self.anchor = (len(self.text), hrefs[0] if len(hrefs) == 1 else None)

    def handle_endtag(self, tag):
        """A label belongs only to its own link, never to the next button or footer."""
        if tag == self.hidden:
            self.hidden = None
        elif tag in BLOCKS:
            self.text.append("\n\n")
        if tag == "a":
            self._finish()

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(" ".join(re.split(r"\s+", data)))  # A line end in HTML is only a space.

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


def sender_domain(sender):
    """The sender's registered domain, such as example.com or example.co.uk; the rest of an address is the sender's own text."""
    labels = sender.rpartition("@")[2].lower().rstrip(".").split(".")
    size = 3 if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else 2
    return ".".join(labels[-size:])
