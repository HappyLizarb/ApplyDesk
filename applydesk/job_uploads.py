"""Stage and revoke the resume, cover letter and transcripts for one job in progress."""

import shutil
from pathlib import Path


def staged_file(staging, entry, document_id):
    """Find a file already approved for this job without replacing the copy selected in a browser."""
    if not document_id:
        return None
    folder = staging.root / document_id
    for path, digest in entry["upload_hashes"].items():
        if Path(path).parent == folder:
            return {"document_id": document_id, "filename": Path(path).name, "path": path, "sha256": digest}
    return None


def unstage(staging, entry, document_id):
    """Revoke a document's paths and remove only its own staged directory."""
    folder = staging.root / document_id
    paths = [path for path in entry["upload_hashes"] if Path(path).parent == folder]
    for path in paths:
        del entry["upload_hashes"][path]
    if paths and folder.parent == staging.root and folder.resolve() == folder:
        shutil.rmtree(folder, ignore_errors=True)


def stage_resume(workspace, run, staging, resume_id):
    """Stage the selected original only if it still matches the resume approved for this run."""
    if resume_id not in run["resume_hashes"]:
        raise ValueError("Choose a resume listed in workspace_overview when the run started.")
    record, source = workspace.resumes.selected(resume_id, run["resume_hashes"][resume_id], with_bytes=True)
    path = staging.stage(resume_id, record["filename"], source)
    return {"document_id": resume_id, "filename": record["filename"], "category": record["category"],
            "path": path, "sha256": record["source_sha256"]}


def own_letter(workspace, job):
    """Return only a letter generated for this job, leaving any unrelated document untouched."""
    try:
        record = workspace.docs.get(job.get("cover_id"))
    except ValueError:
        return None
    if record["kind"] == "document" and record.get("document_type") == "cover_letter" and record.get("job_id") == job["id"]:
        return record
    return None


def stage_letter(workspace, staging, record):
    """Use the verified PDF bytes directly so a later change on disk cannot affect the copy."""
    pdf = workspace.docs.verified_upload(record)
    return staging.stage(record["id"], record["filename"], pdf)


def written_letter(workspace, staging, job):
    """Offer a prior letter and the agent's original text only if both saved files still verify."""
    record = own_letter(workspace, job)
    if not record:
        return None
    try:
        path = stage_letter(workspace, staging, record)
    except (OSError, KeyError, ValueError):
        return None  # A damaged letter can be rewritten and must not block the job.
    return {"document_id": record["id"], "filename": record["filename"], "path": path,
            "sha256": record["sha256"], "text": record["letter_text"]}


def _transcript(workspace, staging, row, hashes):
    """Verify the original and keep an unchanged file selected in an open browser form intact."""
    identity = row["transcript_id"]
    doc = workspace.docs.get(identity)
    stored = Path(doc["source_path"])
    if (doc["kind"] != "transcript" or stored.parent != Path(identity)
            or stored.name not in {"original.pdf", "original.docx"}):
        raise ValueError("Choose a saved school transcript.")
    data = workspace.docs.original_bytes(identity)
    name = "Transcript" + stored.suffix
    path = staging.root / identity / name
    if not (hashes.get(str(path)) == doc["source_sha256"] and path.resolve() == path and path.is_file()
            and path.stat().st_nlink == 1 and path.read_bytes() == data):
        path = staging.stage(identity, name, data)
    return {"document_id": identity, "school_id": row["school_id"], "institution": row["institution"],
            "filename": doc["filename"], "path": str(path), "sha256": doc["source_sha256"]}


def sync_transcripts(workspace, staging, entry, profile):
    """Return current school files and revoke replaced or detached copies without touching the resume or letter."""
    schools = {row["school_id"]: row for row in profile["education"] if row.get("transcript_id")}
    files = []
    for row in schools.values():
        try:
            files.append(_transcript(workspace, staging, row, entry["upload_hashes"]))
        except (OSError, KeyError, ValueError):
            continue  # An unavailable transcript must not block the matched resume.
    previous = entry.get("transcript_ids", {})
    current = {item["school_id"]: item["document_id"] for item in files}
    for identity in set(previous.values()) - set(current.values()):
        unstage(staging, entry, identity)
    entry["upload_hashes"].update({item["path"]: item["sha256"] for item in files})
    entry["transcript_ids"] = current
    return files
