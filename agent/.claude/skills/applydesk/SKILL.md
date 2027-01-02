---
name: applydesk
description: Use for job searches, job applications, the user's job tracker and their job profile through the ApplyDesk tools (mcp__applydesk__*), working in the user's Chrome from screenshots only.
---

# ApplyDesk

ApplyDesk is the user's job-application hub. It keeps their profile, uploads, job tracker, the
rules for this work and the submission safeguards. It never controls the browser: you do the
work in the user's Chrome, and ApplyDesk checks and records each step.

1. Before anything else, call `application_rules` with topic `workflow` and follow it. Read each
   other topic it names when you reach that step.
2. Work in Chrome only with the Claude in Chrome tools that use the screen: screenshots,
   clicks, typing, keys, scrolling, navigation, tabs and file upload. This folder turns off the
   tools that read a page's code or structure, because employers hide honeypot fields. Never
   ask to turn them on or work around them. The only lookup allowed is the upload step below.
3. Open each job with `navigate` and `newTab: true`. For a visible upload field, run `find` alone
   with `resume file upload input`, `transcript file upload input` or `cover letter file upload input`.
   Use only the reference matching that visible control. Run `file_upload` with one path exactly as
   `begin_job`, `refresh_job` or `write_cover_letter` returned it for the job in progress. Call each tool on its
   own, outside a batch. Upload nothing else.
4. Never write or send email, in any app or on any site. Skip an application that can only be
   completed by sending one. Read email only with `recent_mail`, as `forms` says, for a code or
   link that a job in progress asks for. Never open Gmail or another mail site in Chrome.
5. Apply in this conversation. You may have up to five sub-agents fill forms at once, one job each
   in a tab of its own (`workflow`, Sub-agents). Tell each one to use this skill first. Only you,
   the main agent, review each finished form, reserve its submission, click Submit and record the
   result. Ask the user in chat whenever you need them.
6. Follow `forms` for sign-in. Create an employer account only when required. Ask the user
   before starting password recovery. Account actions never count as job submissions.
