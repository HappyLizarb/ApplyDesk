"""Render the agent's plain-text cover letter directly to a US Letter PDF."""

import re
from datetime import date
from html import escape
from io import BytesIO
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph

from .upload_staging import upload_name

MAX_LENGTH = 6000
NO_TEXT = "Pass the whole cover letter as text, from the greeting to your sign-off name."
FONTS = Path("/System/Library/Fonts/Supplemental")
MARGIN = 72  # One inch in PDF points.
# Discard invisible control characters and unpaired surrogates from pasted text.
UNPRINTABLE = re.compile("[^\t\n\r\x20-\x7e\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def applicant_name(identity):
    """The name on the letter: the legal name, with the family name added when the legal name does not already hold it."""
    legal, family = (_plain(identity[key]) for key in ("legal_name", "family_name"))
    words, last = legal.casefold().split(), family.casefold().split()
    held = any(words[start:start + len(last)] == last for start in range(len(words) - len(last) + 1))
    return legal if held else f"{legal} {family}".strip()


def letter_name(identity):
    """The file name the employer sees on the uploaded letter; it names the applicant when a name is saved."""
    return upload_name(f"{applicant_name(identity)} Cover Letter.pdf".strip())


def letter_paragraphs(text):
    """Check the agent's letter and split it on blank lines; the lines inside a paragraph stay separate lines."""
    if not isinstance(text, str):
        raise ValueError(NO_TEXT)
    if len(text) > MAX_LENGTH:
        raise ValueError(f"A cover letter may be at most {MAX_LENGTH:,} characters; this one has {len(text):,}. "
                         "Shorten it and save it again.")
    paragraphs, lines = [], []
    for line in [*text.splitlines(), ""]:
        line = _plain(line)
        if line:
            lines.append(line)
        elif lines:
            paragraphs.append(lines)
            lines = []
    if not paragraphs:
        raise ValueError(NO_TEXT)
    return paragraphs


def letter_text(text):
    """The agent's letter as it is printed, to hand back to the agent: a blank line between paragraphs, one line per line."""
    return "\n\n".join("\n".join(lines) for lines in letter_paragraphs(text))


def _plain(value):
    """One line of printable text with single spaces between its words."""
    return " ".join(UNPRINTABLE.sub("", value).split())


def _contact(identity):
    """Email, phone with its calling code, and city and region on one line; whatever is blank is left out."""
    email, code, phone, city, region = (_plain(identity[key]) for key in ("email", "phone_country_code", "phone", "city", "region"))
    reach = [email, f"{code} {phone}".strip() if phone else "", ", ".join(filter(None, (city, region)))]
    return " | ".join(filter(None, reach))


def _font(text, bold):
    """Embed only the glyphs used in this paragraph, using a wider character set for multilingual names."""
    preferred = "Arial Bold" if bold else "Arial"
    for name in (preferred, "Arial Unicode"):
        path = FONTS / (name + ".ttf")
        if not path.is_file():
            continue
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(path)))
        glyphs = pdfmetrics.getFont(name).face.charToGlyph
        if all(ord(char) in glyphs for char in text):
            return name
    # The built-in PDF fonts cover Western text on systems without the supplemental fonts.
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        raise ValueError("The available fonts cannot display part of this letter. Review the text before uploading.") from None
    return "Helvetica-Bold" if bold else "Helvetica"


def _paragraph(lines, *, bold=False, gap=12):
    """Keep line breaks explicit and escape all supplied text before ReportLab parses the paragraph."""
    font = _font("".join(lines), bold)
    style = ParagraphStyle("Letter", fontName=font, fontSize=11, leading=14, spaceAfter=gap)
    return Paragraph("<br/>".join(escape(line, quote=False) for line in lines), style)


def letter_pdf(identity, text):
    """Lay out the name, contact details, local date and letter with automatic wrapping and page breaks."""
    paragraphs = letter_paragraphs(text)
    name, contact = applicant_name(identity), _contact(identity)
    story = []
    if name:
        story.append(_paragraph([name], bold=True, gap=0 if contact else 12))
    if contact:
        story.append(_paragraph([contact]))
    today = date.today()
    story.append(_paragraph([f"{today:%B} {today.day}, {today.year}"]))
    story.extend(_paragraph(lines) for lines in paragraphs)

    output = BytesIO()
    width, height = letter
    frame = Frame(MARGIN, MARGIN, width - 2 * MARGIN, height - 2 * MARGIN,
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    document = BaseDocTemplate(output, pagesize=letter, pageTemplates=[PageTemplate("Letter", frames=[frame])],
                               title="Cover Letter", author=name)
    document.build(story)
    return output.getvalue()
