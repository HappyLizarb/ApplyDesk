"""Read one email from an employer's sign-in site: which code it holds, whose it is and what it is for.

Anything unclear is refused, so the user enters that code instead of the agent.
"""

import email
import email.header
import email.policy
import re
from html.parser import HTMLParser

from .applicant_answers import company_key
from .submission_pace import PLATFORMS

MAX_TEXT = 20_000  # Characters searched of one message.
NEAR = 120  # Characters between the word "code" and a code that stands alone below it.
# Recruiting systems that send mail from a different domain than their sign-in pages.
SENDERS = {"myworkdayjobs.com": ("myworkday.com", "workday.com"), "greenhouse.io": ("greenhouse-mail.io",),
           "successfactors.com": ("sapsf.com",), "oraclecloud.com": ("oracle.com",)}
SHARED = {*PLATFORMS, *SENDERS}  # Sites used by many employers.
LEGAL_ENDINGS = {"inc", "incorporated", "corp", "corporation", "llc", "ltd", "limited", "plc"}
SECOND_LEVEL = {"ac", "co", "com", "edu", "gov", "net", "org"}  # As in example.co.uk.
HIRING = re.compile(r"\b(?:career|candidate|applicant|application|recruit|talent|hiring|job)\w*", re.I)
BLOCKS = {"address", "br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "p", "table", "td", "th", "tr"}
SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")

# The word before "code" can show that it is another kind of code; those have a first group.
CUE = re.compile(r"\b(?:(zip|postal|job|area|country|promo\w*|discount|coupon|referral|source|dress|qr)[ -]+)?"
                 r"(?:code(?! of conduct)|passcode|pin|otp|one[- ]time password)\b", re.I)
# 482913, 482 913, AB12CD or a8kd92lm; never part of a longer number, and never a year.
CODE = re.compile(r"(?<![\w-])(?<!\d )(?!(?:19|20)\d\d\b)(?:\d{3}[ -]\d{3}|(?=[A-Z0-9]*\d)[A-Z0-9]{4,8}"
                  r"|(?=(?:[A-Za-z]*\d){2})[A-Za-z0-9]{6,8})(?![\w-]| \d)")
USE_NUMBER = re.compile(rf"\b(?:use|enter|type) ({CODE.pattern})(?= to\b)", re.I)  # "Use 482913 to sign in."
# Email and web addresses, clock times, telephone numbers and the username in a greeting can look like codes.
LOOKALIKES = re.compile(r"[^\s@]{1,64}@[\w.-]{0,254}\w|\bhttps?://\S+|\b\d\d?[:.]\d\d ?[ap]\.?m\b|\b\d{3}\.\d{3}\.\d{4}\b"
                        r"|\b(?:hi|hello|hey|dear|welcome(?: back)?),? [^\s,.!:]+(?=[,.!:])", re.I)
CODE_ENDS_LINE = re.compile(r"(\b(?=[A-Za-z]*\d)\w{4,8}[^\S\n]*\n)(?=[^\S\n]*[A-Z\d])")
NOTE_AFTER = re.compile(r"\([^()]*\)[\s.]*$")  # As in "482913 (expires in 10 minutes)".
USE_CODE = re.compile(r"\b(?:use|enter|type|copy|paste) (?:it|(?:this|the|your) (?:\w+ ){0,3}(?:pass)?code)\b", re.I)


def message_parts(content):
    """Decode the subject and inline mail alternatives, skipping attachments and forwarded messages."""
    # The compatibility parser handles malformed headers without expensive normalization.
    message = email.message_from_bytes(content, policy=email.policy.compat32)
    # Some servers write one header per check. A header that the sender added can only hide the sender's own mail.
    if any(re.search(r"\bdmarc=fail\b", str(value), re.I) for value in message.get_all("authentication-results", [])):
        return None
    subject = str(email.header.make_header(email.header.decode_header(str(message["subject"] or "")[:1000])))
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
                parts[kind] = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
            except (LookupError, UnicodeError, ValueError, AttributeError):
                continue
    return " ".join(subject.split()), parts


def message_text(content):
    """Return the subject and readable text, preferring plain text when it contains a code."""
    decoded = message_parts(content)
    if not decoded:
        return None
    subject, parts = decoded
    text = _paragraphs(parts.get("text/plain", ""))
    if "text/html" in parts and not find_codes(text):  # The plain version can be empty or only a notice.
        page = PageText()
        page.feed(parts["text/html"])
        text = _paragraphs("".join(page.text))
    return subject, text


def _paragraphs(text):
    """Join wrapped lines, so that a line end always means the end of a paragraph or a line that ends in a code."""
    text = CODE_ENDS_LINE.sub(r"\1\n", text.replace("\r\n", "\n"))
    return "\n".join(filter(None, (" ".join(part.split()) for part in re.split(r"\n[^\S\n]*\n", text))))[:MAX_TEXT]


class PageText(HTMLParser):
    """The text of an HTML message without its styles, scripts and title."""

    def __init__(self):
        super().__init__()
        self.text, self.hidden = [], None

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "title"}:
            self.hidden = tag
        elif tag in BLOCKS:
            self.text.append("\n\n")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
        elif tag in BLOCKS:
            self.text.append("\n\n")

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(" ".join(re.split(r"\s+", data)))  # A line end in HTML is only a space.


def find_codes(text, company=""):
    """Distinct codes in the same sentence as the word code, or standing alone shortly after it.

    Every candidate around the word is returned, so an unclear email is refused rather than guessed. Only a name
    such as 23andMe is left out.
    """
    sentences = SENTENCE_END.split(LOOKALIKES.sub(" ", text))
    cues = {}  # First eligible cue in each sentence, skipping zip codes, job codes and the like.
    for index, sentence in enumerate(sentences):
        for cue in CUE.finditer(sentence):
            if not cue.group(1):
                cues[index] = cue
                break
    if not cues:
        return []
    found = [match[1] for sentence in sentences for match in USE_NUMBER.finditer(sentence)]
    for index, cue in cues.items():
        sentence = sentences[index]
        before = list(CODE.finditer(sentence, max(0, cue.start() - NEAR), cue.start()))
        found += [match.group() for match in (*before[-1:], *CODE.finditer(sentence, cue.end()))]
    for index in cues:
        following = "\n".join(sentences[index + 1:index + 6])[:NEAR].split("\n")
        following = [NOTE_AFTER.sub("", line).strip(" :*_") for line in following]
        found += [line for line in following if CODE.fullmatch(line)][:1]
    names = _words(company).split()
    return [code for code in dict.fromkeys(re.sub(r"[ -]", "", code) for code in found) if code.casefold() not in names]


def _about_code(text, company):
    """The text up to the code and any later instruction to use it; what else follows is a footer."""
    text = LOOKALIKES.sub(" ", text)
    sentences, codes = SENTENCE_END.split(text), find_codes(text, company)
    last = 0
    for index, sentence in enumerate(sentences):
        compact = re.sub(r"[ -]", "", sentence)
        if any(code in compact for code in codes):
            last = index
    return "\n".join(sentence for index, sentence in enumerate(sentences) if index <= last or USE_CODE.search(sentence))


# Every code that only verifies the user is released. One that changes or ends something stays with them.
NOT_VERIFICATION = re.compile("|".join((
    r"\b(?:chang|updat)(?:e|ing)\b[^.!?\n]{0,30}\b(?:e-?mail|account|phone)\b(?! (?:pref|sett|notif))",
    r"\badd\b[^.!?\n]{0,20}\bphone", r"\bdelet(?:e|ing|ion)\b(?! (?:this|the) (?:e-?mail|message)\b| it\b)", r"\bwithdraw",
    r"\bsign(?:ing)? (?:your|the|an?) (?:\w+ )?(?:offer|contract|agreement|document)", r"\be-?signature")), re.I)


def other_purpose(text, company=""):
    """Why a code must stay with the user, or None for a code that only verifies them."""
    said = _about_code(LOOKALIKES.sub(" ", text), company)
    return "changes or ends something instead of verifying the user" if NOT_VERIFICATION.search(said) else None


def sent_by(sender, site):
    """Whether the sender belongs to the sign-in site's own domain or its recruiting system."""
    base = _base(site)
    return sender_domain(sender) in {base, *SENDERS.get(base, ())}


def for_employer(sender, subject, body, company, site):
    """Whether this code belongs to the employer's careers sign-in, not to another employer or a personal account.

    A shared recruiting system must name the employer. Other mail must be about hiring, and must also name the
    employer unless the site's own name does. Footers and the user's own address do not count as being about hiring.
    """
    base, text = _base(site), f"{subject}\n{body}"
    named = f" {_employer_name(company)} " in f" {_words(text)} "
    account, _, host = sender.casefold().rpartition("@")
    if base in SHARED:
        # Workday sends each employer's mail from that employer's own name, as in example@myworkday.com.
        return named or base == "myworkdayjobs.com" and account == site.split(".")[0].casefold()
    name = company_key(company).split()
    own_site = base.split(".")[0].replace("-", "") in {"".join(name), *name[:1]} - {""}
    return (named or own_site) and bool(host == site.casefold() or HIRING.search(sender) or HIRING.search(_about_code(text, company)))


def sender_domain(sender):
    """The sender's registered domain; the rest of an address is the sender's own text."""
    return _base(sender.rpartition("@")[2])


def _employer_name(company):
    """The company's name as an email writes it, without one legal ending."""
    words = _words(company).split()
    return " ".join(words[:-1] if len(words) > 1 and words[-1] in LEGAL_ENDINGS else words)


def _words(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def _base(host):
    """The registered part of a host name, such as example.com or example.co.uk."""
    labels = host.lower().rstrip(".").split(".")
    size = 3 if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else 2
    return ".".join(labels[-size:])
