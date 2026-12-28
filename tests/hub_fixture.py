"""A workspace with saved listings, and helpers that call the hub tools exactly as the MCP helper does."""

import uuid

from workspace_fixture import WorkspaceFixture

DESCRIPTION = ("Example Co is hiring a hardware test engineer in San Jose. Responsibilities include testing electronic "
               "hardware, writing Python test scripts and documenting laboratory results. Required: Python.")
CONFIRMATION = "Thank you for applying to Example Co. We received your application."
LETTER = ("Dear Hiring Team,\n\nI am applying for the Hardware Engineer role. I test electronic hardware and write Python "
          "test scripts.\n\nSincerely,\nAlex Test")


class HubFixture(WorkspaceFixture):
    job_count = 2  # Listings saved through save_job before each test.

    def setUp(self):
        """Save synthetic listings under one helper session; no browser or network is involved."""
        super().setUp()
        self.session = uuid.uuid4().hex
        self.jobs = [self.save(index)["job_id"] for index in range(self.job_count)]

    def call(self, name, data=None, session=None):
        """Run one tool call for the current (or a given) helper session."""
        return self.w.agent.call(session or self.session, name, {} if data is None else data)

    def save(self, index, **changes):
        """Save listing number index, with any field replaced."""
        listing = {"url": f"https://careers.example.test/jobs/{index}", "company": "Example Co",
                   "title": f"Hardware Engineer {index}", "description": DESCRIPTION, **changes}
        return self.call("save_job", listing)

    def start(self, count=2, mode="submit", locations=(), session=None):
        """Open a run for a fixed request."""
        settings = {"request": "Hardware roles in the Bay Area", "count": count, "mode": mode, "locations": list(locations)}
        return self.call("start_application_run", settings, session)

    def begin(self, run, job_id, resume_id="resume", session=None):
        """Start one job in the run with the given resume."""
        return self.call("begin_job", {"run_id": run["id"], "job_id": job_id, "resume_id": resume_id}, session)

    def finish(self, run, job_id, outcome="skipped", note="Requires five years of experience."):
        """End the job in progress without a submission."""
        return self.call("record_job_outcome", {"run_id": run["id"], "job_id": job_id, "outcome": outcome, "note": note})

    def letter(self, run, job_id, text=LETTER):
        """Save a cover letter for the job in progress."""
        return self.call("write_cover_letter", {"run_id": run["id"], "job_id": job_id, "text": text})

    def reserve(self, run, job_id):
        """Reserve the job's one submission."""
        return self.call("reserve_submission", {"run_id": run["id"], "job_id": job_id})

    def record(self, run, job_id, outcome="submitted", quote=CONFIRMATION):
        """Record what the agent saw after its one click."""
        return self.call("record_submission", {"run_id": run["id"], "job_id": job_id, "outcome": outcome, "quote": quote})

    def submit(self, run, job_id):
        """Begin, reserve and confirm one job; return the recorded result."""
        self.begin(run, job_id)
        self.reserve(run, job_id)
        return self.record(run, job_id)
