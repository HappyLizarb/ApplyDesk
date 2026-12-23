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
   ask to turn them on or work around them. The one exception is the lookup of the resume upload
   field described in the `forms` rules.
3. Open each job with `navigate` and `newTab: true`. For resume uploads, use `find` with the
   exact query in `forms`, then `file_upload` with the returned reference and the resume path
   from `begin_job`. Call each tool on its own, outside a batch.
4. Apply in this conversation, one job at a time. Ask the user in chat whenever you need them.
