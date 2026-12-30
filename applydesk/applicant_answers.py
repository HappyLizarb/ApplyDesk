"""Form answers for one employer: the profile with its disclosures, derived employer answers and today's date."""

import re
import unicodedata
from datetime import date

from .application_terms import disciplinary_question
from .discovery import canonical_url
from .profile_fields import SALARY_CURRENCIES, TEST_SCORES
from .public_source import validate_public_source

DISCIPLINE_ID = "preferences.disciplinary_action"  # The saved fact released only for a matching form question.
PLACEHOLDER_COMPANIES = {"", "unknown", "not assessed", "company", "employer", "n a", "na"}  # As company_key writes them.
COMPANY_ENDINGS = {"inc", "incorporated", "corp", "corporation", "co", "company", "llc", "llp", "lp", "ltd", "limited", "plc", "pbc", "pte",
                   "ag", "bv", "gmbh", "na", "nv", "sa", "se", "and"}


def company_key(name):
    """Compare spellings of one legal name: accents, punctuation, "The", "&" and legal endings do not matter; other words do."""
    # Only Latin accents are dropped; marks in other scripts can change the name.
    text = unicodedata.normalize("NFKC", re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", name))).casefold()
    text = re.sub(r"[.'’‘`]", "", text).replace("&", " and ")
    words = re.sub(r"[^\w]+", " ", text).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and words[-1] in COMPANY_ENDINGS:
        words.pop()
    return " ".join(words)


def listing_company(job):
    """The employer named on the saved listing; a board or account label may name a recruiter instead."""
    company = str(job.get("company") or "").strip()
    source = job.get("public_source")
    if source is None:
        return company
    try:
        validate_public_source(source)
    except ValueError:
        return ""
    targets = (job.get("url"), (job.get("recommendation_source") or {}).get("employer_url"))
    if source["company"] != company and not any(url and canonical_url(url) == canonical_url(source["url"]) for url in targets):
        return ""
    return source["company"].strip()


def employer_names(job):
    """A saved job counts under its tracker name and under the employer on its saved listing."""
    source = job.get("public_source")
    return {company_key(job.get("company") or ""), company_key(source.get("company") or "") if isinstance(source, dict) else ""}


def employer_answers(profile, job):
    """Derive yes/no answers for this employer from the profile's complete company lists."""
    if profile.get("confirmed") is not True:
        return []
    company = listing_company(job)
    name = company_key(company)
    if name in PLACEHOLDER_COMPANIES:
        return []
    history = [company_key(row.get("company", "")) for row in profile.get("experiences", [])]
    relatives = [company_key(value) for value in profile.get("preferences", {}).get("relative_companies", [])]
    answers = [("application.relative_affiliation", f"Relative affiliated with {company}: {'yes' if name in relatives else 'no'}.")]
    answers.append(("application.referral", _referral(profile, company, name)))
    if name in history or (history and all(history)):
        answers.append(("application.employment_history", f"Listed employment at {company}: {'yes' if name in history else 'no'}."))
    return answers


def _referral(profile, company, name):
    """Only a referral saved for this company counts; the list is complete, so anything else is No."""
    row = next((row for row in profile.get("referrals", []) if company_key(row.get("company", "")) == name), None)
    if not row:
        return f"Referred by an employee of {company}: no."
    details = [f"{label}: {row[key]}" for key, label in (("referrer", "referrer"), ("email", "referrer's email")) if row.get(key)]
    return f"Referred by an employee of {company}: yes. " + ("; ".join(details) or "The referrer's name is not saved") + "."


def expected_base_salary(minimum, currency):
    """How to answer expected pay: the posted top amount, else the minimum the user saved in Profile."""
    if minimum:
        yearly = int(minimum)
        unlisted = (f"use the user's minimum desired salary, {yearly:,} {SALARY_CURRENCIES.get(currency, currency)} annually "
                    f"({yearly / 12:,.2f} monthly or {yearly / 2080:,.2f} hourly at 2,080 hours/year); "
                    "if the form uses another currency, ask the user")
    else:
        unlisted = "ask the user, because no minimum desired salary is saved in Profile"
    return ("For expected base pay, request the highest posted base amount applicable to this role and location. "
            "Exclude bonuses, equity, allowances and total compensation. Use the amount and currency from the posting "
            f"and express it in the form's pay period. If base pay is unlisted, {unlisted}. For a dropdown choose the range "
            "containing the target. This preference applies only to expected pay, never current or previous pay.")


def _test_scores(profile):
    """The user decided that a blank score means the test was not taken."""
    scores = profile.get("test_scores", {})
    return "; ".join(f"{label} score: {scores.get(key) or 'Did not take'}" for key, (label, _, _) in TEST_SCORES.items()) + "."


def application_facts(profile, job, previous=()):
    """Give each job fresh, citable company answers and the applicant's standing salary preference."""
    answers = employer_answers(profile, job) + list(previous)
    if profile.get("confirmed") is True:
        answers.append(("application.test_scores", _test_scores(profile)))
    preferences = profile.get("preferences", {})
    pay = expected_base_salary(preferences.get("minimum_salary", ""), preferences.get("minimum_salary_currency") or "USD")
    answers.append(("application.expected_base_salary", pay))
    return [{"id": key, "kind": "salary_preference" if key == "application.expected_base_salary" else "application_answer",
             "text": value, "confirmed": True} for key, value in answers]


def _signing_date():
    """Today's local date for a signature or certification on the form."""
    today = date.today()
    return {"id": f"application.signing_date.{today.isoformat()}", "kind": "application_date", "confirmed": True,
            "text": f"Today's local date for a signature or certification: {today:%Y-%m-%d} ({today:%m/%d/%Y})."}


def _private(fact):
    """Facts withheld from job start: the disciplinary answer and agreements from older builds."""
    return fact["id"] == DISCIPLINE_ID or fact.get("kind") == "application_agreement"


def job_profile(profile, job, previous=()):
    """The applicant's form answers for this job; the disciplinary answer, relatives and other referrals stay private."""
    preferences = {key: value for key, value in profile.get("preferences", {}).items()
                   if key not in {"relative_companies", "disciplinary_action", "disciplinary_kind"}}
    facts = [fact for fact in profile.get("facts", []) if not _private(fact)]
    facts += application_facts(profile, job, previous) + [_signing_date()]
    evidence = [fact for fact in profile.get("chat_evidence", []) if not _private(fact)]
    shared = {key: value for key, value in profile.items() if key != "referrals"}
    return {**shared, "preferences": preferences, "facts": facts, "chat_evidence": evidence,
            "application_company": job.get("company", "")}


def disciplinary_answer(profile, question):
    """Release the saved disciplinary answer only for a question about termination or discipline."""
    fact = next((fact for fact in profile.get("facts", []) if fact["id"] == DISCIPLINE_ID and fact.get("confirmed")), None)
    if profile.get("confirmed") is not True or not fact:
        raise ValueError("No disciplinary-history answer is saved. Ask the user, then leave the question for them if they decline.")
    if not disciplinary_question(question, fact["text"]):
        raise ValueError("This wording does not ask whether the applicant was terminated, asked to resign or disciplined, "
                         "or the saved answer does not cover it: only a No answers involuntary termination and felony or "
                         "misdemeanor conviction questions. Quote the form's exact question, or ask the user.")
    # A Yes also says where it happened, when the user chose that: academic, workplace or both.
    kind = profile.get("preferences", {}).get("disciplinary_kind", "") if fact["text"] == "yes" else ""
    return {"id": fact["id"], "answer": fact["text"], "question": question, **({"applies_to": kind} if kind else {})}
