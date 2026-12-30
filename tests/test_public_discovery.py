"""Saved listings come from employer sites; rows from the retired platform importer stay usable."""

import hashlib
import unittest

from hub_fixture import HubFixture
from applydesk.discovery import canonical_url, require_public_listing
from applydesk.public_source import validate_public_source

URL = "https://careers.example.com/jobs/123/software-engineer"


def saved_listing(complete=True):
    """A row as the retired importer stored it."""
    description = "Company: Example Labs\nTitle: Software Engineer\nLocation: Boston\n\n" + ("Required: Python and testing experience. " * 6).strip()
    return {"platform": "linkedin", "source_url": "https://www.linkedin.com/jobs/view/123/", "job_id": "123", "company": "Example Labs",
            "title": "Software Engineer", "location": "Boston", "description": description,
            "description_sha256": hashlib.sha256(description.encode()).hexdigest(), "captured_at": "2024-01-02T10:00:00+00:00",
            "employer_url": "https://careers.example.test/jobs/123", "complete": complete, "issues": [] if complete else ["Incomplete listing."]}


def public_source():
    """A complete synthetic posting whose URL need not resemble a particular ATS."""
    description = ("Example Co Analyst. Entry hardware role in Boston. Full-time new-grad position. "
                   "Python required. Responsibilities include testing electronic hardware and documenting laboratory results.")
    return {"url": "https://careers.example.test/opening?id=101", "company": "Example Co", "title": "Analyst", "description": description,
            "description_sha256": hashlib.sha256(description.encode()).hexdigest(), "captured_at": "2026-11-12T01:00:00+00:00", "complete": True}


class PublicListingTests(unittest.TestCase):
    """Saved listings must come from employer sites, never from job platforms."""

    def test_platform_hosts_are_rejected(self):
        for host in ("linkedin.com", "www.linkedin.com", "app.joinhandshake.com"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                require_public_listing("https://" + host + "/jobs/123")
        self.assertEqual(require_public_listing("https://linkedin.example.test/jobs/123"), "https://linkedin.example.test/jobs/123")

    def test_capture_hash_and_complete_fields_are_required(self):
        for change in ({"complete": False}, {"company": ""}, {"description_sha256": "wrong"},
                       {"url": "file:///tmp/example"}, {"url": "https://name:secret@example.test"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_public_source({**public_source(), **change})

    def test_canonical_aliases_keep_job_identifiers(self):
        greenhouse = "https://boards.greenhouse.io/acme/jobs/123?gh_jid=123&gh_src=mail&utm_campaign=x#app"
        self.assertEqual(canonical_url(greenhouse), "https://job-boards.greenhouse.io/acme/jobs/123")
        self.assertEqual(canonical_url("https://jobs.lever.co/acme/abc/apply?source=linkedin"), "https://jobs.lever.co/acme/abc")
        self.assertNotEqual(canonical_url(URL + "?job=1"), canonical_url(URL + "?job=2"))


class ImportedRowTests(HubFixture):
    """A row saved by the retired importer keeps its identity and sends the agent to the employer's own site."""

    job_count = 0

    def setUp(self):
        super().setUp()
        self.source = saved_listing()
        job = self.w.store.add_job(self.source["source_url"])
        self.imported = self.w.store.job(job["id"], company=self.source["company"], title=self.source["title"],
                                         recommendation_source=self.source)

    def test_imported_row_is_applied_to_on_its_employer_site(self):
        brief = self.begin(self.start(), self.imported["id"])
        self.assertEqual((brief["job"]["url"], brief["job"]["description"]), (self.source["employer_url"], self.source["description"]))

    def test_submitted_or_incomplete_imports_are_not_eligible(self):
        """Reject these imports at the same boundary an agent uses to open one job."""
        run = self.start()
        for change in ({"status": "submitted"}, {"status": "new", "recommendation_source": saved_listing(complete=False)}):
            with self.subTest(change=change):
                self.w.store.job(self.imported["id"], **change)
                with self.assertRaisesRegex(ValueError, "can't be applied to"):
                    self.begin(run, self.imported["id"])
