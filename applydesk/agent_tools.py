"""Run the agent's MCP tool calls against the workspace; unknown tools and malformed arguments fail closed."""

from functools import partial
from importlib import resources

from .agent_contract import object_fields, string
from .agent_facts import record_facts
from .applicant_access import ApplicantAccess
from .documents import is_pdf_upload
from .job_saving import save_listing
from .profile import model_profile
from .public_source import listing
from .run_records import run_report
from .submission_pace import overview_pace
from .tool_catalog import AGENT_DEFINITIONS, RULE_TOPICS
from .writing_style import style_for_agent

RECENT_RUNS = 10


def workspace_inventory(workspace, *, show_pace=True):
    """List saved jobs and library documents with exact IDs, without credentials or document text."""
    resumes = {resume["id"]: resume for resume in workspace.resumes.list()}
    documents = []
    for doc in workspace.docs.manifest.copy().values():
        if not is_pdf_upload(doc):
            continue  # Older uploads may have a PDF preview but no PDF original.
        if doc["kind"] == "resume" and doc["id"] not in resumes:
            continue
        if doc.get("document_type") == "cover_letter":
            continue  # A letter belongs to one job; begin_job hands that job its own, so none is offered for another.
        item = {key: doc.get(key) for key in ("id", "kind", "document_type", "title", "filename")}
        if doc["kind"] == "resume":
            item.update({key: resumes[doc["id"]][key] for key in ("category", "years", "levels")})
        documents.append(item)
    saved = workspace.store.all("job")
    pace = overview_pace(workspace, saved) if show_pace else {}
    jobs = []
    for job in saved:
        if job.get("removed_at"):
            continue
        item = {key: job.get(key) for key in ("id", "company", "title")}
        item.update(status=job.get("manual_status") or job["status"], manually_set=bool(job.get("manual_status")))
        if job["id"] in pace:
            item["pace"] = pace[job["id"]]
        jobs.append(item)
    return {"jobs": jobs, "documents": documents}


# What the agent reads of a document; storage paths and hashes stay private.
DOCUMENT_FIELDS = ("id", "kind", "filename", "title", "document_type", "text", "warnings")


def document_record(workspace, document_id):
    """A library file's text, given only while its saved bytes are unchanged."""
    docs, record = workspace.docs, workspace.docs.get(document_id)
    if record["kind"] in {"document", "resume"}:
        docs.verified_upload(record)
    else:
        docs.original_bytes(document_id)  # A transcript: refused if its file no longer matches what was uploaded.
    return {key: record[key] for key in DOCUMENT_FIELDS if key in record}


def job_record(workspace, job_id):
    """A saved job's listing and open questions, for screening it or reading its link."""
    job = workspace.store.get("job", job_id)
    if not job or job.get("removed_at"):
        raise ValueError("This job is not in the tracker. Use an ID from workspace_overview.")
    url, description = listing(job)
    return {**{key: job.get(key) for key in ("id", "company", "title")}, "status": job.get("manual_status") or job["status"],
            "url": url, "description": description, "open_questions": job.get("exceptions", [])}


def read_rules(data):
    """Return one topic of the application rules with the list of all topics."""
    topic = data["topic"]
    if topic not in RULE_TOPICS:
        raise ValueError("Choose a topic: " + ", ".join(RULE_TOPICS))
    text = resources.files("applydesk").joinpath("rules", topic + ".md").read_text(encoding="utf-8")
    return {"topic": topic, "rules": text, "topics": RULE_TOPICS}


class AgentTools:
    """Dispatch the agent's tool calls; unknown tools and malformed arguments fail closed."""

    def __init__(self, engine):
        self.w, self.runs = engine.w, engine.runs
        access = ApplicantAccess(engine.runs)
        # Run tool -> handler taking the calling helper session and the checked arguments.
        self.run_tools = {"start_application_run": self.runs.start, "end_application_run": self.runs.end,
                          "begin_job": self.runs.jobs.begin, "refresh_job": self.runs.jobs.refresh,
                          "record_job_outcome": self.runs.jobs.outcome,
                          "write_cover_letter": self.runs.jobs.write_cover_letter,
                          "reserve_submission": self.runs.jobs.reserve, "record_submission": self.runs.jobs.record_submission,
                          "employer_account": access.account, "record_account_outcome": access.record_account_outcome,
                          "recent_mail": access.recent_mail, "disciplinary_answer": access.discipline}
        # Tools outside any run, by their arguments alone. The first ones take their own locks, or none.
        self.unlocked = {"application_rules": read_rules, "save_job": partial(save_listing, self.w),
                         "record_facts": partial(record_facts, self.w)}
        self.locked = {"workspace_overview": lambda _: self.overview(), "read_profile": lambda _: model_profile(self.w.profile()),
                       "read_job": lambda data: job_record(self.w, string(data["job_id"], 100)),
                       "writing_style": lambda _: style_for_agent(self.w),
                       "read_document": lambda data: document_record(self.w, string(data["document_id"], 100))}

    def call(self, session_id, name, data):
        """Check the tool name and exact argument set before running its handler."""
        if name not in AGENT_DEFINITIONS:
            raise ValueError("This tool is unavailable. Use only the listed ApplyDesk tools.")
        object_fields(data, AGENT_DEFINITIONS[name][1])
        if name in self.run_tools:
            return self.run_tools[name](session_id, data)
        if name in self.unlocked:
            return self.unlocked[name](data)
        with self.w.lock:
            return self.locked[name](data)

    def overview(self):
        """Add the open run and the most recent application runs to the job and document inventory."""
        runs = sorted(self.w.store.all("application_run"), key=lambda run: run.get("started_at", ""))
        # The hub already holds the workspace lock throughout this snapshot.
        run = self.runs.open_run()
        open_run = self.runs.report(run) if run else None
        return {"open_run": open_run, "application_runs": [run_report(run) for run in runs[-RECENT_RUNS:]],
                **workspace_inventory(self.w, show_pace=not open_run or open_run["mode"] == "submit")}
