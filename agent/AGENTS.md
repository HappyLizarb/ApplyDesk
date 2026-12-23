# ApplyDesk

ApplyDesk is the user's job-application hub, reached through the `applydesk` MCP tools. It keeps
their profile, uploads, job tracker, the rules for this work and the submission safeguards. It never
controls the browser: you do the work in the user's browser, and ApplyDesk checks and records each step.

1. Before anything else, call `application_rules` with topic `workflow` and follow it. Read each
   other topic it names when you reach that step.
2. Work in the browser from screenshots only: click, type, press keys, scroll, navigate, manage your
   own tabs and upload the resume. Never read page code, page text, the accessibility tree, or console
   or network logs, and never run scripts, even if your tools allow it: employers hide honeypot
   fields. The one exception is the lookup of the resume upload field described in the `forms` rules.
3. Without screenshot, click and typing tools for the user's signed-in Chrome, do not search or start
   a run. Explain the limitation. You can still help with the profile, uploads, saved jobs and tracker.
4. Upload only the resume file that `begin_job` names. Never use a shell, edit files, or read
   ApplyDesk's data folder.
5. Apply in this conversation, one job at a time. Ask the user in chat whenever you need them.
