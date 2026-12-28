"""Shared URL normalization and visible listing checks for public job research."""

import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunparse

TRACKING = {"source", "ref", "referrer", "gh_src", "lever-origin", "lever-source[]", "trackingid"}
PLATFORM_HOSTS = {"linkedin.com", "joinhandshake.com"}
LISTING_URL_ERROR = "The public listing needs its observed HTTP or HTTPS URL."


def canonical_url(url):
    """Deduplicate tracking aliases while preserving query parameters that identify jobs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    host = "job-boards.greenhouse.io" if host == "boards.greenhouse.io" else host
    path = parsed.path.rstrip("/")
    if host in {"jobs.lever.co", "jobs.ashbyhq.com"}:
        path = re.sub(r"/(apply|application)$", "", path)
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
             if not key.lower().startswith("utm_") and key.lower() not in TRACKING
             and not (key == "gh_jid" and path.endswith("/" + value))]
    netloc = host + (":" + str(parsed.port) if parsed.port and parsed.port not in {80, 443} else "")
    return urlunparse((parsed.scheme.lower(), netloc, path, "", urlencode(sorted(query)), ""))


def public_job_url(url, error="Enter a public HTTP or HTTPS job URL without credentials."):
    """Accept a web address without embedded credentials, without opening the link."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(error)
    return url


def require_public_listing(url):
    """Only new captures need an employer site. Hand-entered links and saved imports can name a job board."""
    host = (urlsplit(url).hostname or "").rstrip(".")
    if any(host == platform or host.endswith("." + platform) for platform in PLATFORM_HOSTS):
        raise ValueError("Find and read this job on its public employer careers site; listings on job platforms are not saved.")
    return public_job_url(url, LISTING_URL_ERROR)
