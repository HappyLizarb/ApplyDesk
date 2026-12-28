"""Application runs the user asks for in the agent's chat: their settings, the open run and keep-awake."""

import uuid

from .agent_contract import string
from .hub_jobs import ENDED_EARLY, HubJobs
from .idle_sleep import IdleSleepGuard
from .run_records import recover_attempts, run_report, save_run
from .storage import now
from .tool_catalog import RUN_MODES

MAX_LOCATIONS = 10
JOB_IN_PROGRESS = ("Your agent is applying to a job. Try again once it records that job's outcome, "
                   "or after it ends the run.")  # Also shown while several are in progress: the next step is the same.
USER_QUIT = "The user quit ApplyDesk, which ended this run. Ask the user before starting another run."


def run_plan(workspace, data):
    """Check the settings the agent passed from the user's request; the profile must be confirmed."""
    if data["mode"] not in RUN_MODES:
        raise ValueError("Use mode submit, or fill_only when the user will submit the forms themselves.")
    count = data["count"]
    if type(count) is not int or count < 1:
        raise ValueError("Ask the user how many applications to make, and pass that number as count.")
    if not workspace.profile()["confirmed"]:
        raise ValueError("Confirm your profile before unattended applications.")
    return {"request": string(data["request"], 2000), "mode": data["mode"], "limit": count,
            "locations": _locations(data["locations"])}


def _locations(values):
    """Up to ten distinct places; an empty list, or Anywhere alone, means unrestricted."""
    if not isinstance(values, list):
        raise ValueError("Pass locations as a list of places, or [] for Anywhere.")
    places = [string(place, 200) for place in values]
    folded = [place.casefold() for place in places]
    if folded in ([], ["anywhere"]):
        return ["Anywhere"]
    if len(places) > MAX_LOCATIONS or len(set(folded)) != len(folded) or "anywhere" in folded:
        raise ValueError("List up to ten distinct locations, or [] for Anywhere.")
    return places


class HubRuns:
    """One open run at a time; its count and settings come from the user's request in the agent's chat."""

    def __init__(self, engine):
        self.w = engine.w
        # The workspace lock also guards the open run, so UI removals and agent calls lock in one order.
        self.lock = self.w.lock
        self.run = None
        self.awake = IdleSleepGuard()  # Keeps the Mac awake while a run is open.
        self.jobs = HubJobs(self)
        self._recover()

    def start(self, session_id, data):
        """Open a run with the user's request, mode, count and locations; an idle earlier run ends."""
        plan = run_plan(self.w, data)
        with self.lock:
            self.require_idle()
            self._close("ended")
            hashes = {record["id"]: record["source_sha256"] for record in self.w.resumes.list()}
            self.run = {"id": uuid.uuid4().hex, "origin": "mcp", "session_id": session_id, "status": "running",
                        "started_at": now(), "in_progress": {}, "results": [], "resume_hashes": hashes, **plan}
            self.save(self.run)
            return self.report(self.run)

    def end(self, session_id, data):
        """End the open run from any session; jobs left in progress are closed safely."""
        with self.lock:
            run = self.run
            if not run or run["id"] != data["run_id"] or run["status"] != "running":
                raise ValueError(self._closed_message(data["run_id"]))
            self._close("ended")
            return self.report(run)

    def current(self, session_id, run_id):
        """The open run, started in this agent session."""
        run = self.run
        if not run or run["id"] != string(run_id, 100) or run["status"] != "running":
            raise ValueError(self._closed_message(run_id))
        if run["session_id"] != session_id:
            raise ValueError("This run was started in an earlier agent session. End it and start a new run. "
                             "A sub-agent stops and reports this to the main agent instead.")
        return run

    def open_run(self):
        """The open run, or None once it completed, ended or was interrupted."""
        with self.lock:
            return self.run if self.run and self.run["status"] == "running" else None

    def quit(self):
        """The user quit ApplyDesk: end the open run so the agent asks before starting another."""
        with self.lock:
            self._close("quit")
        self.close()

    def require_idle(self):
        """Refuse a new run, deletions and removals while a job is in progress."""
        with self.lock:
            if self.run and self.run["status"] == "running" and self.run["in_progress"]:
                raise ValueError(JOB_IN_PROGRESS)

    def save(self, run, interrupted_job_ids=()):
        """Persist the run and let the Mac sleep again when it ends."""
        save_run(self.w, run, interrupted_job_ids)
        self.awake.keep_awake(self.open_run() is not None)

    def close(self):
        """Let the Mac sleep and remove staged uploads when ApplyDesk quits; the next launch marks an open run interrupted."""
        self.awake.keep_awake(False)
        run = self.run or {}
        if self.jobs.release_uploads(run):  # Without the service, the upload hook must find no file to allow.
            save_run(self.w, run)

    def _close(self, status):
        """Close the open run, keeping its record, its counts and any interrupted jobs."""
        run = self.run
        if not run or run["status"] != "running":
            return
        interrupted = self.jobs.abandon(run)
        run.update(status=status, in_progress={}, finished_at=now())
        self.save(run, interrupted)

    def _closed_message(self, run_id):
        """Why a named run is not open; a run the user quit is not replaced without asking them."""
        stored = self.w.store.get("application_run", string(run_id, 100)) or {}
        if stored.get("status") == "quit":
            return USER_QUIT
        return "This run is not open. Start a new run for the user's request."

    def _recover(self):
        """After a restart nothing is in progress: an open run ends as interrupted and its jobs are closed."""
        self.w.staging.clear()  # A crash can leave copies behind that no job may attach any more.
        for run in self.w.store.all("application_run"):
            if run["status"] == "running":
                self.run = run
                self._close("interrupted")
        recover_attempts(self.w)
        for job in self.w.store.all("job"):
            if job["status"] == "preparing":  # A crash between claiming a row and saving its run leaves no run to close it.
                self.w.store.job(job["id"], status="needs_review", exceptions=[ENDED_EARLY])

    def report(self, run):
        """Summarize a run for the agent: counts, settings and each job's result."""
        return {**run_report(run), "request": run["request"], "locations": run["locations"],
                "in_progress": list(run["in_progress"]), "results": run["results"]}
