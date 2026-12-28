"""Check the provenance of a saved public job listing."""

import hashlib

from .discovery import LISTING_URL_ERROR, public_job_url

MAX_DESCRIPTION = 120000


def listing(job):
    """The address to apply at and the description: the saved listing's, else what the tracker row holds."""
    source = job.get("public_source") or job.get("recommendation_source") or {}
    return source.get("url") or source.get("employer_url") or job["url"], source.get("description") or job.get("details", "")


def validate_public_source(source):
    """Validate stored capture provenance before using it to prepare an application."""
    fields = ("url", "company", "title", "description", "description_sha256", "captured_at")
    if not isinstance(source, dict) or source.get("complete") is not True:
        raise ValueError("Read the complete public job listing before preparing it.")
    if any(not isinstance(source.get(key), str) or not source[key].strip() for key in fields):
        raise ValueError("The public listing is missing its company, role or source capture.")
    public_job_url(source["url"], LISTING_URL_ERROR)
    digest = hashlib.sha256(source["description"].encode()).hexdigest()
    if len(source["description"]) > MAX_DESCRIPTION or digest != source["description_sha256"]:
        raise ValueError("The saved public description changed. Read the listing again.")
    return source
