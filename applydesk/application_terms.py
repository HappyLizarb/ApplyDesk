"""Match a form's disciplinary-history question to the applicant's saved answer."""

import re


# A positive answer applies only to the full union of events and institutions in the profile field.
APPLICANT = r"(?:(?:have you (?:ever |previously )?been|were you(?: ever| previously)?) )?"
TERMINATION = r"(?:terminated|fired|dismissed|discharged)"
RESIGNATION = r"(?:asked|requested) to resign"
ALTERNATIVE = r"\s*,?\s*(?:and/or|or|/)\s*(?:been )?"
BOTH_EVENTS = rf"(?:{TERMINATION}{ALTERNATIVE}{RESIGNATION}|{RESIGNATION}{ALTERNATIVE}{TERMINATION})"
ARTICLE = r"(?:(?:any|an?|any prior|any previous) )?"
WORK = ARTICLE + r"(?:jobs?|employment|employers?|places? of employment|positions?)"
SCHOOL = ARTICLE + r"(?:(?:academic|educational) institutions?|schools?)"
BOTH_DOMAINS = rf"(?:{WORK}{ALTERNATIVE}{SCHOOL}|{SCHOOL}{ALTERNATIVE}{WORK})"
END = r"\s*[.*:]*\s*$"
DISCIPLINE = re.compile(APPLICANT + BOTH_EVENTS + r",? from " + BOTH_DOMAINS + END, re.I)
# A negative answer also rules out a subset, such as an employment termination for cause.
NARROW_DISCIPLINE = re.compile(APPLICANT + rf"(?:{BOTH_EVENTS}|{TERMINATION}|{RESIGNATION}),? from "
                              + rf"(?:{BOTH_DOMAINS}|{WORK}|{SCHOOL})"
                              + r"(?: for (?:cause|misconduct)| (?:in|within) the (?:past|last) \d+ years?)?" + END, re.I)
# The user's No also answers these narrower questions; a Yes never does, because it does not say which event took place.
PAST = r"(?:(?:have you|has the applicant) (?:ever |previously )?been|were you(?: ever| previously)?) "
INVOLUNTARY = re.compile(PAST + rf"(?:involuntarily )?{TERMINATION}(?: or {RESIGNATION})?,? (?:from|by) "
                         r"(?:(?:any|an?|your) )?(?:previous |prior |former |past )?(?:employers?|jobs?|positions?|employment)" + END, re.I)
OFFENCE = r"(?:(?:an?|any) )?(?:felony|misdemeanou?r|crime|criminal offen[cs]e)"
CONVICTION = re.compile(PAST + rf"convicted of {OFFENCE}(?:{ALTERNATIVE}{OFFENCE})*"
                        r"(?: (?:in|within) the (?:past|last) \d+ years?)?" + END, re.I)


def disciplinary_question(wording, value):
    """Release a saved answer for the applicant's matching employment or academic disclosure."""
    if value not in {"yes", "no"} or not isinstance(wording, str):
        return False
    patterns = (DISCIPLINE, NARROW_DISCIPLINE, INVOLUNTARY, CONVICTION) if value == "no" else (DISCIPLINE,)
    return any(pattern.fullmatch(line.strip(" *:")) for line in re.split(r"[\n?!;]|(?<=\.)\s+", wording) for pattern in patterns)
