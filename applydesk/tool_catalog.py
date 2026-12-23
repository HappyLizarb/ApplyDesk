"""Tool names, descriptions and argument schemas the MCP helper offers the agent."""

# Kept import-free so the stdio helper can list tools without loading the workspace.
FACT_KINDS = ["skill", "education", "projects", "professional_experience", "language", "preference",
              "application_answer", "veteran_service"]
RUN_MODES = ["submit", "fill_only"]  # Submit applications, or fill forms for the user to submit.
JOB_OUTCOMES = ["needs_input", "filled", "skipped"]  # Ways a job ends without a submission.
SUBMISSION_OUTCOMES = ["submitted", "not_sent", "unknown"]  # What the agent saw after its one click.
ACCOUNT_ACTIONS = ["sign_in", "create_account", "reset_password"]
# Rule topic -> what it covers; each topic is one markdown file in the rules folder.
RULE_TOPICS = {
    "workflow": "Screen-only browsing, the tools, and a request from start to finish. Read first.",
    "search": "Choosing roles, searching employer sites and saving listings.",
    "screening": "Qualifications, work eligibility and matching the user's request.",
    "facts": "Recording profile facts and answering form questions from them.",
    "forms": "Filling forms, terms and permissions, employer accounts and the final review.",
    "workday": "Notes for each step of a Workday application.",
    "submission": "Reserving the one submission, clicking once and recording the outcome.",
}

TEXT = {"type": "string"}
RUN_JOB = {"run_id": TEXT, "job_id": TEXT}  # Every job tool names the open run and its job in progress.

# Reading the workspace, rules, saved jobs and profile facts.
HUB_TOOLS = {
    "workspace_overview": ("List saved jobs with tracker status, uploads with the kind of job each resume is for, recent runs and the open run, "
                           "with exact IDs. Read application_rules with topic workflow first.", {}),
    "read_profile": ("Read the user's confirmed profile and recorded facts with their IDs. Voluntary disclosures, "
                     "referrals and relatives' companies are left out; begin_job gives a job's full form answers.", {}),
    "read_job": ("Read a saved job's address, status, available description and open questions by job ID. "
                 "A link added by hand may have no description yet.", {"job_id": TEXT}),
    "read_document": ("Read the text of an upload by its document ID from workspace_overview. Use the upload instead of "
                      "asking the user to paste it.", {"document_id": TEXT}),
    "application_rules": ("Read ApplyDesk's application rules on one topic. Read workflow first, then each topic before "
                          "that part of the work.", {"topic": {"type": "string", "enum": list(RULE_TOPICS)}}),
    "save_job": ("Save one matching listing you read on the employer's site: its address, the company and title exactly "
                 "as shown, and the complete description (responsibilities, requirements and compensation).", {
        "url": TEXT, "company": TEXT, "title": TEXT, "description": TEXT}),
    "writing_style": ("Read the user's own writing guide. Read it before you write any answer in the user's words.", {}),
    "record_facts": ("Save profile facts you derived from the saved profile, documents or the user's statements, or "
                     "retract earlier ones by ID. State the basis for each fact. Facts are saved without further review "
                     "and change future application answers.", {
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "text": TEXT, "kind": {"type": "string", "enum": FACT_KINDS}, "basis": TEXT},
            "required": ["text", "kind", "basis"], "additionalProperties": False}},
        "retract_ids": {"type": "array", "items": TEXT}}),
}

# One run per request, one job at a time, one submission per listing.
RUN_TOOLS = {
    "start_application_run": ("Open a run for the user's request in chat: their request in one sentence, the number of "
                              "applications they asked for (ask them if they did not say), the mode, and required "
                              "locations ([] for anywhere). Returns the run and its ID.", {
        "request": TEXT, "count": {"type": "integer", "minimum": 1}, "mode": {"type": "string", "enum": RUN_MODES},
        "locations": {"type": "array", "items": TEXT}}),
    "begin_job": ("Start one saved job in the open run with the resume to attach (the one for this kind of job, "
                  "else General). Returns the listing, the resume file's path, the saved sign-in name, the "
                  "applicant's form answers and the wait before this platform's next submission. One job at a time.", {**RUN_JOB, "resume_id": TEXT}),
    "record_job_outcome": ("End the job in progress without a submission: needs_input (note: the exact question for the "
                           "user), filled (fill-only runs; note: a short summary) or skipped (note: the reason, quoting "
                           "the listing).", {**RUN_JOB, "outcome": {"type": "string", "enum": JOB_OUTCOMES}, "note": TEXT}),
    "reserve_submission": ("Reserve this listing's one submission immediately before clicking the form's final submit "
                           "control once. Refused if the listing was already attempted or the run's count is used.", RUN_JOB),
    "record_submission": ("Record what you saw after the one click: submitted (quote the employer's confirmation exactly), "
                          "not_sent (quote the form's visible error; the slot comes back) or unknown (quote what you see, "
                          "or \"\").", {**RUN_JOB, "outcome": {"type": "string", "enum": SUBMISSION_OUTCOMES}, "quote": TEXT}),
    "employer_account": ("Get the employer's username and password for the sign-in, signup or password-reset page you are "
                         "on, for the job in progress. sign_in uses the saved account, create_account makes one (never a "
                         "second), reset_password replaces the saved password for the site's reset form. max_length: the "
                         "site's stated maximum password length, or null.", {
        **RUN_JOB, "sign_in_url": TEXT, "action": {"type": "string", "enum": ACCOUNT_ACTIONS},
        "max_length": {"type": ["integer", "null"]}}),
    "sign_in_code": ("Get the newest sign-in code emailed for this employer's saved account, when the sign-in page you are on "
                     "asks for one and the user connected their mailbox. Codes for new accounts, password changes or proving "
                     "that a person is applying stay with the user.", {**RUN_JOB, "sign_in_url": TEXT}),
    "disciplinary_answer": ("Get the saved answer to a form question about being terminated, asked to resign or "
                            "disciplined, for the job in progress. Quote the form's exact question.", {**RUN_JOB, "question": TEXT}),
    "end_application_run": ("End the open run when the user asks you to stop or no eligible jobs remain. A job in progress "
                            "is closed as needing input; a reserved submission becomes uncertain.", {"run_id": TEXT}),
}

AGENT_DEFINITIONS = {**HUB_TOOLS, **RUN_TOOLS}
# Tools that change nothing, so an agent may call them without asking the user first.
READ_ONLY_TOOLS = {"workspace_overview", "read_job", "read_profile", "read_document", "application_rules", "writing_style"}


def input_schema(properties):
    """Require every listed argument and reject extras, as strict tool calling expects."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def agent_tool_schemas():
    """List the MCP-exposed tools with their JSON input schemas."""
    return [{"name": name, "description": description, "input_schema": input_schema(properties)}
            for name, (description, properties) in AGENT_DEFINITIONS.items()]
