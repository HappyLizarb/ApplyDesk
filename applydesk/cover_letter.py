"""Lay out a cover letter the agent wrote as a plain business letter; ApplyDesk renders this DOCX to the PDF an employer receives."""

import re
from datetime import date
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

from .document_import import NS, W
from .upload_staging import upload_name

MAX_LENGTH = 6000  # Characters of letter text; one full page holds about half of that.
NO_TEXT = "Pass the whole cover letter as text, from the greeting to your sign-off name."
FONT, SIZE = "Arial", "22"  # 11 pt, written in half-points, in a sans-serif face that Word and LibreOffice both have.
INCH, GAP = "1440", "240"  # Twentieths of a point: each page margin, and one line of space after a paragraph.
# Control characters, and the few others XML cannot carry. They print as nothing, and pasted text may hold them.
UNPRINTABLE = re.compile("[^\t\n\r\x20-\x7e\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
PACKAGE = "http://schemas.openxmlformats.org/package/2006/"
OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
WORD_DOCUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
# The two fixed parts that tell a reader where the letter is; none of the user's or the agent's text goes into them.
CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 f'<Types xmlns="{PACKAGE}content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 f'<Override PartName="/word/document.xml" ContentType="{WORD_DOCUMENT}"/></Types>')
RELATIONSHIPS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 f'<Relationships xmlns="{PACKAGE}relationships">'
                 f'<Relationship Id="rId1" Type="{OFFICE_DOCUMENT}" Target="word/document.xml"/></Relationships>')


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


def letter_docx(identity, text):
    """Build the letter: the applicant's name and contact line, today's date, then the text as the agent wrote it."""
    paragraphs = letter_paragraphs(text)
    document = etree.Element(W + "document", nsmap={"w": NS["w"]})
    body = _element(document, "body")
    name, contact = applicant_name(identity), _contact(identity)
    if name:
        _paragraph(body, [name], "0" if contact else GAP, bold=True)
    if contact:
        _paragraph(body, [contact], GAP)
    today = date.today()
    _paragraph(body, [f"{today:%B} {today.day}, {today.year}"], GAP)
    for lines in paragraphs:
        _paragraph(body, lines, GAP)
    section = _element(body, "sectPr")
    _element(section, "pgSz", w="12240", h="15840")  # US Letter.
    _element(section, "pgMar", top=INCH, right=INCH, bottom=INCH, left=INCH, header="720", footer="720", gutter="0")
    package = BytesIO()
    with ZipFile(package, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", RELATIONSHIPS)
        archive.writestr("word/document.xml", etree.tostring(document, xml_declaration=True, encoding="UTF-8", standalone=True))
    return package.getvalue()


def _plain(value):
    """One line of printable text with single spaces between its words."""
    return " ".join(UNPRINTABLE.sub("", value).split())


def _contact(identity):
    """Email, phone with its calling code, and city and region on one line; whatever is blank is left out."""
    email, code, phone, city, region = (_plain(identity[key]) for key in ("email", "phone_country_code", "phone", "city", "region"))
    reach = [email, f"{code} {phone}".strip() if phone else "", ", ".join(filter(None, (city, region)))]
    return " | ".join(filter(None, reach))


def _element(parent, name, **attributes):
    """Add one WordprocessingML element; lxml escapes every value, so no text can become markup."""
    return etree.SubElement(parent, W + name, {W + key: value for key, value in attributes.items()})


def _paragraph(body, lines, after, bold=False):
    """Add one left-aligned paragraph in the letter's font; each further line starts after a line break."""
    paragraph = _element(body, "p")
    _element(_element(paragraph, "pPr"), "spacing", after=after)
    run = _element(paragraph, "r")
    style = _element(run, "rPr")
    _element(style, "rFonts", ascii=FONT, hAnsi=FONT, eastAsia=FONT, cs=FONT)
    if bold:
        _element(style, "b")
    _element(style, "sz", val=SIZE)
    _element(style, "szCs", val=SIZE)
    for index, line in enumerate(lines):
        if index:
            _element(run, "br")
        _element(run, "t").text = line
