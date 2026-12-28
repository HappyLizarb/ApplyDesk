"""Read and validate plain profile fields, academic scores and school attachments."""

import re
import uuid

# Label and score range of each optional test. A blank score means the test was not taken.
TEST_SCORES = {"sat": ("SAT", 400, 1600), "act": ("ACT", 1, 36), "gre": ("GRE", 260, 340)}


# Currencies the user can name for their minimum desired salary, by ISO code, as the agent reads them.
SALARY_CURRENCIES = {"USD": "US dollars", "CAD": "Canadian dollars", "EUR": "euros", "GBP": "British pounds",
                     "AUD": "Australian dollars", "NZD": "New Zealand dollars", "CHF": "Swiss francs",
                     "SEK": "Swedish kronor", "NOK": "Norwegian kroner", "DKK": "Danish kroner", "PLN": "Polish zloty",
                     "CNY": "Chinese yuan", "HKD": "Hong Kong dollars", "TWD": "New Taiwan dollars", "JPY": "Japanese yen",
                     "KRW": "South Korean won", "SGD": "Singapore dollars", "INR": "Indian rupees",
                     "AED": "UAE dirhams", "ILS": "Israeli shekels", "MXN": "Mexican pesos", "BRL": "Brazilian reais"}


def text(value, limit=10000):
    """Reject structured or excessive input at the local API boundary."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError("Profile fields must contain plain text.")
    result = str(value).strip()
    if len(result) > limit:
        raise ValueError(f"A profile field exceeds {limit} characters.")
    return result


def test_scores(raw):
    """Allow a numeric score, an explicit non-participation answer or an empty field."""
    if not isinstance(raw, dict):
        raise ValueError("Test scores must be an object.")
    result = {}
    for key, (label, low, high) in TEST_SCORES.items():
        value = text(raw.get(key, ""), 50)
        if value.casefold() == "did not take":
            value = "Did not take"
        elif value and not (re.fullmatch(r"[0-9]{1,4}", value) and low <= int(value) <= high):
            raise ValueError(f"Enter a {label} score from {low} to {high}, or leave it blank if you did not take the test.")
        result[key] = value
    return result


def validate_schools(result, previous, transcript_ids):
    """Check school ownership and accept new links only to actual transcript uploads."""
    prior = {row.get("school_id"): row.get("transcript_id", "") for row in previous.get("education", [])}
    schools, owners = {}, {}
    for row in result["education"]:
        school = row["school_id"] = row["school_id"] or uuid.uuid4().hex
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", school):
            raise ValueError("Invalid school identifier.")
        name = row["institution"]
        document = row["transcript_id"]
        if schools.setdefault(school, (name, document)) != (name, document):
            raise ValueError("Degrees at the same school must share one school name and transcript.")
        if not document:
            continue
        if owners.setdefault(document, school) != school:
            raise ValueError("Choose a separate transcript for each school.")
        if document != prior.get(school) and document not in transcript_ids:
            raise ValueError("Choose a saved transcript or upload it again.")


def detach_transcript(profile, identity):
    """Only unlink the chosen file, keeping the previous profile intact for deletion rollback."""
    rows = [{**row, "transcript_id": ""} if row["transcript_id"] == identity else row for row in profile["education"]]
    return profile if rows == profile["education"] else {**profile, "education": rows, "revision": profile["revision"] + 1}
