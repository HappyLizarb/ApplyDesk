"""Run the agent's MCP tool calls against the workspace; unknown tools and malformed arguments fail closed."""

import hashlib

from .agent_contract import object_fields, string
from .agent_facts import record_facts
from .applicant_access import ApplicantAccess
from .application_rules import read_rules
from .job_saving import save_listing
from .profile import model_profile
from .public_source import listing
from .run_records import run_report
from .tool_catalog import AGENT_DEFINITIONS
from .writing_style import style_for_agent

RECENT_RUNS = 10


def workspace_inventory(workspace):
    """List saved jobs and library documents with exact IDs, without credentials or document text."""
    resumes = {resume["id"]: resume for resume in workspace.resumes.list()}
    documents = []
    for doc in workspace.docs.manifest.copy().values():
        if doc.get("removed_from_library_at") or (doc["kind"] == "resume" and doc["id"] not in resumes):
            continue
        item = {key: doc.get(key) for key in ("id", "kind", "document_type", "title", "filename")}
        if doc["kind"] == "resume":
            item.update({key: resumes[doc["id"]][key] for key in ("category", "years", "levels")})
        documents.append(item)
    jobs = [{**{key: job.get(key) for key in ("id", "company", "title")}, "status": job.get("manual_status") or job["status"],
             "manually_set": bool(job.get("manual_status"))} for job in workspace.store.all("job") if not job.get("removed_at")]
    return {"jobs": jobs, "documents": documents}


# Document fields the agent may read; storage paths of the originals stay private.
DOCUMENT_FIELDS = ("id", "kind", "filename", "title", "document_type", "blocks", "text", "source_sha256", "sha256",
                   "docx_sha256", "template_id", "image_paths", "source_image_paths", "confirmed", "warnings")


def document_record(workspace, document_id):
    """Verify a library file's original bytes and return its readable content and preview hashes."""
    docs, record = workspace.docs, workspace.docs.get(document_id)
    if record.get("removed_from_library_at"):
        raise ValueError("This upload was deleted from ApplyDesk.")
    if record["kind"] in {"document", "resume"}:
        docs.verify(document_id)
    else:
        if hashlib.sha256(docs.asset(record["source_path"]).read_bytes()).hexdigest() != record["source_sha256"]:
            raise ValueError("Source file changed; upload it again.")
        if record["kind"].endswith("_template"):
            docs._verify_template(record)
    result = {key: record[key] for key in DOCUMENT_FIELDS if key in record}
    paths = record.get("image_paths", []) + record.get("source_image_paths", [])
    result["image_sha256"] = {path: hashlib.sha256(docs.asset(path).read_bytes()).hexdigest() for path in paths}
    return result


def job_record(workspace, job_id):
    """A saved job's listing and open questions, for screening it or reading its link."""
    job = workspace.store.get("job", job_id)
    if not job or job.get("removed_at"):
        raise ValueError("This job is not in the tracker. Use an ID from workspace_overview.")
    url, description = listing(job)
    return {**{key: job.get(key) for key in ("id", "company", "title")}, "status": job.get("manual_status") or job["status"],
            "url": url, "description": description, "open_questions": job.get("exceptions", [])}


class AgentTools:
    """Dispatch the agent's tool calls; unknown tools and malformed arguments fail closed."""

    def __init__(self, engine):
        self.w, self.runs = engine.w, engine.runs
        access = ApplicantAccess(engine.runs)
        # Run tool -> handler taking the calling helper session and the checked arguments.
        self.run_tools = {"start_application_run": self.runs.start, "end_application_run": self.runs.end,
                          "begin_job": self.runs.jobs.begin, "record_job_outcome": self.runs.jobs.outcome,
                          "reserve_submission": self.runs.jobs.reserve, "record_submission": self.runs.jobs.record_submission,
                          "employer_account": access.account, "disciplinary_answer": access.discipline,
                          "sign_in_code": access.sign_in_code}

    def call(self, session_id, name, data):
        """Check the tool name and exact argument set before running its handler."""
        if name not in AGENT_DEFINITIONS:
            raise ValueError("This tool is unavailable. Use only the listed ApplyDesk tools.")
        object_fields(data, AGENT_DEFINITIONS[name][1])
        if name in self.run_tools:
            return self.run_tools[name](session_id, data)
        return self._hub_tool(name, data)

    def _hub_tool(self, name, data):
        """Tools that read the workspace or add to it outside any run."""
        if name == "application_rules":
            return read_rules(data)
        if name == "save_job":
            return save_listing(self.w, data)
        if name == "record_facts":
            return record_facts(self.w, data)
        with self.w.lock:
            if name == "workspace_overview":
                return self.overview()
            if name == "read_profile":
                return model_profile(self.w.profile())
            if name == "read_job":
                return job_record(self.w, string(data["job_id"], 100))
            if name == "writing_style":
                return style_for_agent(self.w)
            return document_record(self.w, string(data["document_id"], 100))

    def overview(self):
        """Add the open run and the most recent application runs to the job and document inventory."""
        runs = sorted(self.w.store.all("application_run"), key=lambda run: run.get("started_at", ""))
        with self.runs.lock:
            run = self.runs.open_run()
            open_run = self.runs.report(run) if run else None
        return {"open_run": open_run, "application_runs": [run_report(run) for run in runs[-RECENT_RUNS:]],
                **workspace_inventory(self.w)}
