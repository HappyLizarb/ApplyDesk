"""Tool names, descriptions and argument schemas the MCP helper offers the agent."""

# Kept import-free so the stdio helper can list tools without loading the workspace.
FACT_KINDS = ["skill", "education", "projects", "professional_experience", "language", "preference",
              "application_answer", "veteran_service"]
RUN_MODES = ["submit", "fill_only"]  # Submit applications, or fill forms for the user to submit.
MAX_IN_PROGRESS = 5  # Forms being filled at once: the main agent hands each to one sub-agent, then checks and submits it itself.
JOB_OUTCOMES = ["needs_input", "filled", "skipped"]  # Ways a job ends without a submission.
SUBMISSION_OUTCOMES = ["submitted", "not_sent", "unknown"]  # What the agent saw after its one click.
ACCOUNT_ACTIONS = ["sign_in", "create_account", "reset_password"]
ACCOUNT_OUTCOMES = ["confirmed", "rejected", "unknown"]  # Result on the employer portal, independent of submission.
LINK_PURPOSES = ["confirm_email", "sign_in"]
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
RUN_JOB = {"run_id": TEXT, "job_id": TEXT}  # Every job tool names the open run and one of its jobs in progress.

# Reading the workspace, rules, saved jobs and profile facts.
HUB_TOOLS = {
    "workspace_overview": ("List saved jobs, uploads, recent runs and the open run with exact IDs. Job pace, when present, "
                           "shows the platform wait for scheduling equally preferred submissions, not eligibility. "
                           "Read application_rules with topic workflow first.", {}),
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
    "writing_style": ("Read the user's own writing guide. Read it before you write any answer or cover letter in the "
                      "user's words.", {}),
    "record_facts": ("Save profile facts you derived from the saved profile, documents or the user's statements, or "
                     "retract earlier ones by ID. State the basis for each fact. Facts are saved without further review "
                     "and change future application answers.", {
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "text": TEXT, "kind": {"type": "string", "enum": FACT_KINDS}, "basis": TEXT},
            "required": ["text", "kind", "basis"], "additionalProperties": False}},
        "retract_ids": {"type": "array", "items": TEXT}}),
}

# One run per request, up to MAX_IN_PROGRESS jobs in progress, one submission per listing.
RUN_TOOLS = {
    "start_application_run": ("Open a run for the user's request in chat: their request in one sentence, the number of "
                              "applications they asked for (ask them if they did not say), the mode, and required "
                              "locations ([] for anywhere). Returns the run and its ID.", {
        "request": TEXT, "count": {"type": "integer", "minimum": 1}, "mode": {"type": "string", "enum": RUN_MODES},
        "locations": {"type": "array", "items": TEXT}}),
    "begin_job": ("Start one saved job in the open run with the resume to attach (the one for this kind of job, "
                  "else General). Returns the listing, the paths of the files to attach (the resume, linked transcripts "
                  "and any cover letter already written for this job), the employer account status, the applicant's form "
                  "answers and the wait before this platform's next submission. Up to 5 jobs may be in progress at once, each "
                  "at a different company and filled by its own sub-agent; otherwise work one job at a time.",
                  {**RUN_JOB, "resume_id": TEXT}),
    "refresh_job": ("Get a job in progress's current answers and the files it may attach again: after a profile change, "
                    "before the main agent reviews a form that a sub-agent filled, and when a job in progress is handed "
                    "to another sub-agent. Keep the same draft, recheck affected fields and attachments on screen, then "
                    "repeat the final review.", RUN_JOB),
    "record_job_outcome": ("End a job in progress without a submission: needs_input (note: the exact question for the "
                           "user), filled (fill-only runs; note: a short summary) or skipped (note: the reason, quoting "
                           "the listing; the job is then removed from the tracker). Main agent only: a sub-agent "
                           "reports back instead.", {
        **RUN_JOB, "outcome": {"type": "string", "enum": JOB_OUTCOMES}, "note": TEXT}),
    "write_cover_letter": ("Save the cover letter you wrote for the job in progress, when its form requires one. Pass the "
                           "whole letter from the greeting to your sign-off name, with a blank line between paragraphs. "
                           "ApplyDesk adds the applicant's name, contact details and today's date, stores the PDF in the "
                           "app and returns its path to attach. Calling it again replaces the letter.", {**RUN_JOB, "text": TEXT}),
    "reserve_submission": ("Reserve this listing's one submission immediately before sending the application. Main agent "
                           "only, after its own review of the form; a sub-agent never calls this. One reservation at a time. "
                           "Never reserve for account actions. If the profile changed, refresh_job and review the form "
                           "again.", RUN_JOB),
    "record_submission": ("Record what you saw after the one click: submitted (quote the employer's confirmation exactly), "
                          "not_sent (quote the form's visible error; the slot comes back) or unknown (quote what you see, "
                          "or \"\"). Main agent only.", {**RUN_JOB, "outcome": {"type": "string", "enum": SUBMISSION_OUTCOMES}, "quote": TEXT}),
    "employer_account": ("For the current job, sign_in checks the saved login. Prefer guest access over optional signup. "
                         "Use create_account only for required registration. Ask before requesting recovery. Use reset_password "
                         "only on an approved reset form. Report the portal result with record_account_outcome. "
                         "max_length is the site's stated maximum password length, or null.", {
        **RUN_JOB, "sign_in_url": TEXT, "action": {"type": "string", "enum": ACCOUNT_ACTIONS},
        "max_length": {"type": ["integer", "null"]}}),
    "record_account_outcome": ("Report what the portal showed after using employer_account credentials. Use the same action "
                               "and original sign-in page address. Confirm only on clear success. Do not include a password, "
                               "verification code or reset link. This does not submit an application.", {
        **RUN_JOB, "sign_in_url": TEXT, "action": {"type": "string", "enum": ACCOUNT_ACTIONS},
        "outcome": {"type": "string", "enum": ACCOUNT_OUTCOMES}}),
    "sign_in_code": ("Get the newest code this employer's site emailed the user, whenever the page you are on asks for an "
                     "emailed code: signing in, a new account, an identity check before or after the form, or an approved "
                     "password reset. Pass the address of that page. Always use this before asking the user for a code.",
                     {**RUN_JOB, "sign_in_url": TEXT}),
    "open_sign_in_link": ("Main agent only. When the active employer page requests email confirmation or a magic sign-in, "
                          "open one verified email link in Chrome. Pass the requesting HTTPS page without query or fragment, "
                          "never the email link. Check the result visually. Never use for password resets or submission.", {
        **RUN_JOB, "sign_in_url": TEXT, "purpose": {"type": "string", "enum": LINK_PURPOSES}}),
    "disciplinary_answer": ("Get the saved answer to a form question about being terminated, asked to resign, "
                            "disciplined, or convicted of a felony or misdemeanor, for the job in progress. Quote the form's exact question. A Yes may come with applies_to: "
                            "academic, workplace or both.", {**RUN_JOB, "question": TEXT}),
    "end_application_run": ("End the open run when the user asks you to stop or no eligible jobs remain. Jobs in progress "
                            "are closed as needing input; a reserved submission becomes uncertain. Main agent only.",
                            {"run_id": TEXT}),
}

AGENT_DEFINITIONS = {**HUB_TOOLS, **RUN_TOOLS}
# Tools that change nothing, so an agent may call them without asking the user first.
READ_ONLY_TOOLS = {"workspace_overview", "read_job", "read_profile", "read_document", "application_rules", "writing_style"}


def input_schema(properties):
    """Require every listed argument and reject extras, as strict tool calling expects."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
