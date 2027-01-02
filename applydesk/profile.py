"""Confirmed facts are the only source of reusable application answers."""

import copy
import re
from urllib.parse import urlparse

from .profile_fields import SALARY_CURRENCIES, TEST_SCORES, test_scores, text, validate_schools

AUTH_STATUSES = {"authorized_no_sponsor", "authorized_need_sponsor", "not_authorized"}
IMMIGRATION_STATUSES = {"", "us_citizen", "us_national", "permanent_resident", "f1_opt", "f1_stem_opt", "f1_cpt", "other_work_authorized", "other_unsure"}
CLEARANCE_STATUSES = {"us_citizen", "us_national"}  # Only these statuses show the clearance choices.
NO_CLEARANCE = ("No - eligible and willing to get one", "No - not seeking one")
CLEARANCES = (*NO_CLEARANCE, "Public Trust", "Confidential", "Secret", "Top Secret", "Top Secret/SCI", "DOE L", "DOE Q",
              "Previously held - now inactive")
WEBSITE_TYPES = {"LinkedIn", "Portfolio", "GitHub", "Handshake", "Indeed"}
DISCLOSURES = {"yes", "no", "decline", "unknown"}
DISCLOSURE_FIELDS = ("disability", "veteran", "veteran_service", "race", "ethnicity", "hispanic", "gender", "pronouns",
                     "disciplinary_action")
DISCIPLINARY_KINDS = ("", "academic", "workplace", "both")  # Where a Yes to disciplinary action happened; blank if not said.
ROW_FIELDS = {
    "education": ["institution", "degree", "field", "gpa", "gpa_scale", "start", "end", "coursework", "school_id", "transcript_id"],
    "experiences": ["company", "title", "job_type", "start", "end", "location", "details"],
    "projects": ["name", "start", "end", "details", "url"],
    "languages": ["name", "proficiency"],
    "industries": ["name", "years", "levels"],
    "websites": ["type", "url"],
    "authorizations": ["country", "status", "sponsorship_required", "immigration_status", "restrictions", "clearances"],
    "referrals": ["company", "referrer", "email"],
}


def empty_profile():
    """Default sensitive answers to unknown rather than an assumed no."""
    return {"identity": dict.fromkeys(["legal_name", "given_name", "family_name", "preferred_name", "email", "phone_country_code", "phone",
                                       "phone_type", "street_address", "city", "region", "postal_code", "country"], ""),
            **{key: [] for key in ROW_FIELDS}, "test_scores": dict.fromkeys(TEST_SCORES, ""), "skills": [], "facts": [], "chat_evidence": [],
            "preferences": {"levels": [], "disability": "unknown", "veteran": "unknown", "veteran_service": "unknown",
                            "race": "", "ethnicity": "", "hispanic": "unknown", "gender": "", "pronouns": "",
                            "age_18_or_older": "unknown", "relative_companies": [], "disciplinary_action": "unknown",
                            "disciplinary_kind": "", "minimum_salary": "", "minimum_salary_currency": "USD",
                            "drivers_license": "unknown", "drivers_license_state": "", "willing_to_relocate": "unknown"},
            "confirmed": False, "revision": 0}


def profile_with_defaults(profile):
    """Add newly introduced fields on read without rewriting or reconfirming saved facts."""
    defaults = empty_profile()
    result = {**defaults, **copy.deepcopy(profile)}
    result["identity"] = {**defaults["identity"], **result["identity"]}
    result["preferences"] = {**defaults["preferences"], **result["preferences"]}
    for section, fields in ROW_FIELDS.items():
        blank = {key: [] if key in ("levels", "clearances") else "" for key in fields}
        result[section] = [{**blank, **row} for row in result[section]]
    return result


def with_roles(profile, roles):
    """Show the job preferences kept on resumes as the profile's roles and, once confirmed, as its facts."""
    result = {**profile, "industries": copy.deepcopy(roles)}
    result["preferences"] = {**profile["preferences"], "levels": list(dict.fromkeys(level for role in roles for level in role["levels"]))}
    result["facts"] = [fact for fact in profile.get("facts", []) if fact["kind"] != "industries"]
    if profile["confirmed"]:
        result["facts"].extend(_row_facts("industries", result["industries"]))
        # Older chat evidence can contain industry facts as well.
        result["facts"].extend(copy.deepcopy(fact) for fact in profile.get("chat_evidence", []) if fact["kind"] == "industries")
    return result


def _profile_fields(raw):
    """Normalize the profile identity and bound the fields in each repeated section."""
    if not isinstance(raw, dict) or not isinstance(raw.get("identity", {}), dict) or not isinstance(raw.get("preferences", {}), dict):
        raise ValueError("Profile identity and preferences must be objects.")
    identity = raw.get("identity", {})
    if not isinstance(identity.get("postal_code", ""), str):
        raise ValueError("Postal code must be text, preserving any letters and leading zeros.")
    result = empty_profile()
    result["identity"] = {key: text(identity.get(key, ""), 500) for key in result["identity"]}
    for section, fields in ROW_FIELDS.items():
        rows = raw.get(section, [])
        if not isinstance(rows, list) or len(rows) > 100 or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"Invalid {section} rows.")
        result[section] = [{key: _string_list(row.get(key, [])) if key == "levels" else _string_list(row.get(key) or [])
                            if key == "clearances" else text(row.get(key, "")) for key in fields} for row in rows]
    return result


def validate_profile(raw, previous, transcript_ids=()):
    """Normalize user input and discard client-supplied claims of fact confirmation."""
    result = _profile_fields(raw)
    result["test_scores"] = test_scores(raw.get("test_scores", {}))
    result["skills"] = _string_list(raw.get("skills", []))
    result["preferences"] = _profile_preferences(raw.get("preferences", {}), result["industries"])
    if result["identity"]["country"].upper() != "US":  # A state names a US licence only.
        result["preferences"]["drivers_license_state"] = ""
    _normalize_phone(result["identity"])
    _normalize_authorizations(result)
    _validate_rows(result)
    result["confirmed"] = raw.get("confirmed") is True
    if result["confirmed"] and not all(result["identity"][key] for key in ("legal_name", "email")):
        raise ValueError("Legal name and email are required before confirming your profile.")
    result["revision"] = previous.get("revision", 0) + 1
    validate_schools(result, previous, transcript_ids)
    result["chat_evidence"] = copy.deepcopy(previous.get("chat_evidence", []))
    result["facts"] = facts_for(result) if result["confirmed"] else []
    return result


def _profile_preferences(pref, industries):
    """Preserve explicit optional disclosures without deriving any answer from other facts."""
    result = {"levels": list(dict.fromkeys(level for row in industries for level in row["levels"]))}
    for key in ("disability", "veteran", "veteran_service", "hispanic"):
        value = pref.get(key, "unknown")
        if value not in DISCLOSURES:
            raise ValueError(f"Invalid {key} answer.")
        result[key] = value
    if result["veteran_service"] == "no" and result["veteran"] == "yes":
        raise ValueError("Review veteran status and protected veteran status. These answers conflict.")
    for key in ("race", "ethnicity", "gender", "pronouns"):
        result[key] = text(pref.get(key, ""), 200)
    if result["race"] in ("", "decline"):
        result["ethnicity"] = ""
    for key, label in (("age_18_or_older", "age 18 or older"), ("disciplinary_action", "disciplinary action"),
                       ("drivers_license", "a valid driver's license"), ("willing_to_relocate", "willing to relocate")):
        value = pref.get(key, "unknown")
        if value not in ("unknown", "yes", "no"):
            raise ValueError(f"Choose Yes or No for {label}, or leave it unanswered.")
        result[key] = value
    state = text(pref.get("drivers_license_state", ""), 50)
    result["drivers_license_state"] = state if result["drivers_license"] == "yes" else ""
    kind = pref.get("disciplinary_kind", "")
    if kind not in DISCIPLINARY_KINDS:
        raise ValueError("Choose Academic, Workplace or Both for the disciplinary action, or leave it unanswered.")
    result["disciplinary_kind"] = kind if result["disciplinary_action"] == "yes" else ""
    companies = pref.get("relative_companies", [])
    if not isinstance(companies, list) or any(not isinstance(name, str) for name in companies):
        raise ValueError("Enter company names as a list of text values.")
    result["relative_companies"] = _string_list(companies)
    result["minimum_salary"], result["minimum_salary_currency"] = _salary(pref)
    return result


def _salary(pref):
    """Normalize a whole annual amount and its currency, preserving a blank minimum."""
    salary = re.sub(r"[,\s$]", "", text(pref.get("minimum_salary", ""), 50))
    if salary and not (re.fullmatch(r"[0-9]{1,9}", salary) and int(salary)):
        raise ValueError("Enter your minimum desired salary as a whole yearly amount, such as 80,000, or leave it blank.")
    currency = pref.get("minimum_salary_currency") or "USD"
    if currency not in SALARY_CURRENCIES:
        raise ValueError("Choose a listed currency for your minimum desired salary.")
    return salary.lstrip("0"), currency


def _normalize_phone(identity):
    """Reject conflicting phone prefixes and store a selected code only once."""
    if identity.get("phone_type", "") not in {"", "mobile", "home"}:
        raise ValueError("Choose mobile or home for the phone type, or leave it unknown.")
    code, phone = identity["phone_country_code"], identity["phone"]
    if code and not re.fullmatch(r"\+[1-9]\d{0,2}", code):
        raise ValueError("Choose a valid international calling code.")
    if code and phone.startswith("+"):
        if not phone.startswith(code):
            raise ValueError("The phone number conflicts with the selected calling code.")
        identity["phone"] = phone[len(code):].lstrip()


def _normalize_authorizations(profile):
    """Preserve explicit legal permission while storing sponsorship independently."""
    for row in profile["authorizations"]:
        if row["sponsorship_required"] not in {"", "yes", "no"}:
            raise ValueError("Choose Yes or No for sponsorship.")
        row["status"] = row["status"] or "unknown"
        if row["status"] in {"authorized_no_sponsor", "authorized_need_sponsor"} and row["sponsorship_required"]:
            row["status"] = "authorized_need_sponsor" if row["sponsorship_required"] == "yes" else "authorized_no_sponsor"
        _normalize_immigration(row)


def _normalize_immigration(row):
    """Keep US-only restrictions active solely for an explicit no-sponsorship answer."""
    if row["country"].upper() != "US" or row["sponsorship_required"] != "no":
        row["immigration_status"], row["restrictions"] = "", ""
    elif row["immigration_status"] not in IMMIGRATION_STATUSES:
        raise ValueError("Choose a listed US immigration status or leave it blank.")
    row["clearances"] = _clearances(row.get("clearances") or []) if row["immigration_status"] in CLEARANCE_STATUSES else []


def _clearances(selected):
    """Keep listed choices in menu order; a No answer cannot stand beside an active clearance."""
    if any(value not in CLEARANCES for value in selected):
        raise ValueError("Choose listed security clearances.")
    held = [value for value in selected if value not in (*NO_CLEARANCE, CLEARANCES[-1])]
    if len([value for value in selected if value in NO_CLEARANCE]) + bool(held) > 1:
        raise ValueError("Choose either one No answer or the security clearances you hold now.")
    return [value for value in CLEARANCES if value in selected]


def _string_list(values):
    """Keep unique human-entered skills and seniority selections."""
    if not isinstance(values, list) or len(values) > 200:
        raise ValueError("Expected a list with at most 200 entries.")
    cleaned = (text(value, 500) for value in values)
    return list(dict.fromkeys(value for value in cleaned if value))


def _validate_rows(profile):
    """Keep country and website semantics explicit and unambiguous."""
    countries = []
    for row in profile["authorizations"]:
        row["country"] = row["country"].upper()
        if len(row["country"]) != 2 or row["status"] not in AUTH_STATUSES | {"unknown"}:
            raise ValueError("Choose a country and a valid work authorization answer.")
        countries.append(row["country"])
    if len(countries) != len(set(countries)):
        raise ValueError("Use one authorization entry per country.")
    for row in profile["websites"]:
        if row["type"] not in WEBSITE_TYPES:
            raise ValueError("Choose LinkedIn, Portfolio, GitHub, Handshake, or Indeed.")
        parsed = urlparse(row["url"])
        if parsed.scheme != "https" or not parsed.hostname or parsed.username:
            raise ValueError("Profile website links must be HTTPS URLs.")
    for row in profile["referrals"]:
        if not row["company"]:
            raise ValueError("Enter the company for each referral.")
        if row["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", row["email"]):
            raise ValueError("Enter a valid email address for the referral, or leave it blank.")


def _row_facts(section, rows):
    """Keep row numbers stable and exclude internal links and desired job levels from qualifications."""
    kind = {"experiences": "professional_experience", "skills": "skill", "languages": "language"}.get(section, section)
    for index, row in enumerate(rows):
        value = row if isinstance(row, str) else "; ".join(
            f"{key}: {', '.join(item) if isinstance(item, list) else item}" for key, item in row.items()
            if item and key not in {"levels", "school_id", "transcript_id"})
        if value:
            yield {"id": f"{section}.{index}", "text": value, "kind": kind, "confirmed": True}


def facts_for(profile):
    """Give stable source IDs to confirmed facts for model citations and audit."""
    facts = []
    for key, value in profile["identity"].items():
        if value:
            facts.append({"id": f"identity.{key}", "text": value, "kind": "identity", "confirmed": True})
    for section in ["education", "experiences", "projects", "skills", "languages", "industries", "authorizations", "websites"]:
        facts.extend(_row_facts(section, profile.get(section, [])))
    for key in DISCLOSURE_FIELDS:
        value = profile["preferences"].get(key, "unknown")
        if value not in {"", "unknown"}:
            facts.append({"id": f"preferences.{key}", "text": value, "kind": "disclosure", "confirmed": True})
    age = profile["preferences"].get("age_18_or_older", "unknown")
    if age in ("yes", "no"):
        facts.append({"id": "preferences.age_18_or_older", "text": "18 years or older: " + age,
                      "kind": "application_answer", "confirmed": True})
    license_, state = profile["preferences"].get("drivers_license", "unknown"), profile["preferences"].get("drivers_license_state", "")
    if license_ in ("yes", "no"):
        issued = f" (issued by {state})" if license_ == "yes" and state else ""
        facts.append({"id": "preferences.drivers_license", "text": f"Valid driver's license: {license_}{issued}",
                      "kind": "application_answer", "confirmed": True})
    relocate = profile["preferences"].get("willing_to_relocate", "unknown")
    if relocate in ("yes", "no"):
        # The user decided that relocating always comes with a Yes to needing relocation assistance.
        help_ = "; needs relocation assistance: yes" if relocate == "yes" else ""
        facts.append({"id": "preferences.willing_to_relocate", "text": f"Willing to relocate: {relocate}{help_}",
                      "kind": "application_answer", "confirmed": True})
    facts.extend(copy.deepcopy(profile.get("chat_evidence", [])))
    return facts


def model_profile(profile):
    """Omit voluntary sensitive disclosures from document generation and job screening."""
    result = copy.deepcopy(profile)
    for key in (*DISCLOSURE_FIELDS, "relative_companies", "disciplinary_kind"):
        result["preferences"].pop(key, None)
    result.pop("referrals", None)
    result["facts"] = [fact for fact in result["facts"] if fact["kind"] != "disclosure"]
    return result
