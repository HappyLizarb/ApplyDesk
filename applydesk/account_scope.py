"""Conservative employer and sign-in boundaries for saved applicant accounts."""

import hashlib
from urllib.parse import urlsplit


def employer_key(job):
    """Match spelling exactly except for case and whitespace; never guess company aliases."""
    company = " ".join(str(job.get("company") or "").split()).casefold()
    if company in {"", "unknown", "unknown company", "not assessed", "company", "employer", "n/a"}:
        raise ValueError("Identify the employer before saving or creating an applicant account.")
    return hashlib.sha256(company.encode()).hexdigest()


def https_origin(url):
    """Credential scope is the exact HTTPS host and port, never a hostname suffix."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Credentials require an HTTPS page and form destination without embedded credentials.")
    host = parsed.hostname.lower()
    host = f"[{host}]" if ":" in host else host
    return "https://" + host + (f":{parsed.port}" if parsed.port and parsed.port != 443 else "")
