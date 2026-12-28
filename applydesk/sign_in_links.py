"""Recognize employer account links without fetching them or exposing them in errors."""

import re
from urllib.parse import unquote, urlsplit

from .account_scope import https_origin
from .sign_in_mail import MAX_TEXT, NOT_VERIFICATION, PageText, message_parts

MANUAL = "This email does not have one safe link for the requested action. Ask the user to handle it."
WEB_ADDRESS = re.compile(r"""https?://[^\s<>"']+""", re.I)
CONFIRM = re.compile(r"\b(?:(?:confirm|verify|validate|activate) (?:your |my |this |the )?"
                     r"(?:candidate )?(?:e-?mail|account|profile|registration)|e-?mail (?:verification|confirmation))\b", re.I)
SIGN_IN = re.compile(r"\b(?:sign[ -]?in|log[ -]?in|magic link)\b", re.I)
# A button or sentence can use login language while authorizing a different action.
SENSITIVE = re.compile(r"\b(?:reset|recover\w*|withdraw\w*|signatur\w*|agreement|contract|purchase|payment|pay|captcha|"
                       r"submit\w*|submission|accept (?:an? |the |your )?(?:offer|terms)|consent to|"
                       r"(?:new|change|update|choose|set) (?:your |my )?(?:e-?mail|password|phone))\b", re.I)
# Only DNS names with a nonnumeric final label. This excludes IP literals and short local names.
AUTHORITY = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::[1-9]\d{0,4})?", re.I | re.ASCII)
ROUTES = {
    "confirm_email": re.compile(r"(?:^|[/_.-])(?:verify|verification|confirm|activate|activation|validate)", re.I),
    "sign_in": re.compile(r"(?:^|[/_.-])(?:magic|log[-_]?in|sign[-_]?in|passwordless|auth(?:enticate)?\b)", re.I),
}
UNSAFE_ROUTE = re.compile(r"reset|recover|withdraw|delete|change|update|purchase|payment|contract|agreement|submit|"
                          r"unsubscribe|signature|consent|accept|captcha|redirect|forward|callback|track|/\.\.?([/?#]|$)", re.I)
DESTINATION = re.compile(r"(?:^|[?&#;])(?:url|uri|link|next|continue|return|returnto|target|goto|dest(?:ination)?)"
                         r"(?:[_-]?(?:url|uri|to))?=", re.I)


class _Buttons(PageText):
    """Collect the text inside each anchor, including labels split across inline tags."""

    def __init__(self):
        super().__init__()
        self.buttons = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        """Keep the actual href separate from visible text, with no evaluation of scripts or styles."""
        super().handle_starttag(tag, attrs)
        if tag == "a" and not self.hidden:
            hrefs = [value for key, value in attrs if key == "href"]
            self.anchor = (len(self.text), hrefs[0] if len(hrefs) == 1 else None)

    def handle_endtag(self, tag):
        """A label belongs only to its own link, never to the next button or footer."""
        super().handle_endtag(tag)
        if tag == "a" and self.anchor is not None:
            start, href = self.anchor
            label = " ".join("".join(self.text[start:]).split())
            self.buttons.append((label, href))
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
            action_label = label or previous
            yield action_label, found.group().rstrip(".,;)]")
            end = found.end()
        # Avoid rescanning a long paragraph for every subsequent line of bare URLs.
        previous = (action_label if end else line)[-256:]


def _purpose(label, subject):
    """Require an explicit action label. A short confirmation button needs matching subject context."""
    label = WEB_ADDRESS.sub("", label).strip()
    if CONFIRM.search(label) or (label.lower() in {"verify", "confirm", "activate"} and CONFIRM.search(subject)):
        return "confirm_email"
    if SIGN_IN.search(label):
        return "sign_in"
    return None


def message_with_links(content):
    """Return the mail's visible text and labelled destinations, keeping URLs out of employer matching."""
    decoded = message_parts(content)
    if not decoded:
        return None
    subject, parts = decoded
    plain = parts.get("text/plain", "")
    page = _Buttons()
    page.feed(parts.get("text/html", ""))
    page.close()
    subject = WEB_ADDRESS.sub(" ", subject)
    text = WEB_ADDRESS.sub(" ", plain + "\n" + "".join(page.text))
    body = " ".join(text.split())
    buttons = [*page.buttons, *_plain_links(plain)]
    actions = [(action, href) for label, href in buttons if (action := _purpose(label, subject))]
    # Keep one extra character to distinguish a complete body from an oversized message.
    return subject, body[:MAX_TEXT + 1], actions


def _safe_link(href, origin, purpose):
    """Validate the exact initial HTTPS destination, inspecting decoded routing without rewriting signed bytes."""
    if not href or len(href) > 4096 or not href.isascii() or re.search(r"[\\\x00-\x20\x7f]", href):
        return False
    try:
        parts = urlsplit(href)
        if not AUTHORITY.fullmatch(parts.netloc) or https_origin(href) != origin:
            return False
    except ValueError:
        return False
    if parts.hostname.endswith((".localhost", ".local", ".internal", ".localdomain")):
        return False
    route = href[len(parts.scheme) + 3 + len(parts.netloc):]
    for _ in range(3):
        decoded = unquote(route)
        if decoded == route:
            break
        route = decoded
    if "%" in route or re.search(r"[\\\x00-\x1f\x7f]|//|https?:", route, re.I):
        return False
    if DESTINATION.search(route) or UNSAFE_ROUTE.search(route):
        return False
    return bool(ROUTES[purpose].search(re.split(r"[?#]", route, maxsplit=1)[0]))


def choose_link(subject, body, candidates, origin, purpose):
    """A single unambiguous action may proceed. Withhold every link if the message is unsafe."""
    if purpose not in ROUTES:
        raise ValueError(MANUAL)
    if not candidates:
        return None
    text = f"{subject} {body}"
    choices = set(candidates)
    if len(body) > MAX_TEXT or len(choices) != 1 or SENSITIVE.search(text) or NOT_VERIFICATION.search(text):
        raise ValueError(MANUAL)
    action, href = choices.pop()
    if action != purpose or not _safe_link(href, origin, purpose):
        raise ValueError(MANUAL)
    return href
