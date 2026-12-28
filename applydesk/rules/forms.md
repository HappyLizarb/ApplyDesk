# Filling an application form

You fill the employer's form in the user's Chrome, from the screen (see `workflow`). The job
passed screening: carry on even if a listed skill is missing from the profile, and answer a form
question about it from confirmed facts, or ask the user.

A sub-agent fills its one form by these rules too. It stops before the final review and the
control that sends the application, which belong to the main agent, and reports back instead of
asking the user (topic `workflow`, Sub-agents).

## How to work

- Read the current labels, values and context; explore unfamiliar forms. Scroll to see the
  rest of each page. Open menus before choosing options. In a searchable dropdown, type the
  answer and click the exact option. Check the value after the menu closes. Escape closes a menu
  that blocks scrolling.
- Stay with this job in its own tab (topic `workflow`, Tabs). Use a second tab only for a step of
  this application, and close it when that step is done. Once
  the portal shows this requisition as a saved draft, finish that draft. If the portal has no
  application for it, start from the original posting.
- Include saved websites in matching fields even when optional. Preserve user edits.
- Attach only the files ApplyDesk returns for this job: `resume.path`, the `path` of each entry in
  `transcripts` (use the latest list from `begin_job` or `refresh_job`), `cover_letter.path`
  when present in `begin_job` or `refresh_job`, and the `path` that
  `write_cover_letter` returns. Attach each to the visible field for that kind of file, required
  or optional. For a transcript, use the entry whose `school_id` and `document_id` match that
  school's `school_id` and `transcript_id` in the profile. Match the degree and attendance period
  when school names repeat. Ask if the match is ambiguous. A cover letter goes only where the form
  requires one: you write it and do not ask the user for it (topic `facts`), and an optional
  cover-letter field stays empty. Never attach a file in place of another kind, a preview, or
  anything else.
  1. Click the visible upload control. In Codex use only the native file picker. Verify the
     picker is open, use Go to Folder (Command-Shift-G) and enter the exact staged path for
     this job there. Never browse other files or type a path into a web page. If you cannot
     see or operate the picker, ask the user to attach the file. Never inspect page elements.
     Claude Code follows its own upload skill instead.
  2. Verify the selected file before clicking Open. Attach one file at a time.
  3. Check the file name in a screenshot: the resume keeps the user's file name, a transcript is
     `Transcript.pdf` or `Transcript.docx`, and a cover letter ends in `Cover Letter.pdf`. Then
     correct any resume autofill against the profile.
- If a required file is missing or an upload fails, finish the other fields and ask the user
  to attach the requested document. Record `needs_input` until the attachment is visible. Do not
  ask for a required cover letter: write it (topic `facts`). Leave unmatched optional fields blank.
- Recover from a validation error by reading the page again. Do not repeat an action that had
  no effect.
- Do not press Enter in a form. Use visible buttons for sign-in, required registration and
  navigation. Only the final action that sends the job application needs `reserve_submission`.
  If a button also submits the application, follow `submission` before clicking it.

## Terms and permissions

- Accept required employer terms for account creation and submission directly on the form,
  including read-and-agree boxes and consent expressed by submitting. Do not open linked
  notices.
- Extra permissions beyond the required terms (marketing, talent-community sign-ups, optional
  data sharing) need the user's approval in chat. Without it, leave them unselected.
- Some forms ask the applicant to certify that they completed the application personally or without
  automated help. You cannot certify that. Record `needs_input` so the user can complete it.
- Reject optional cookies when the choice is offered.

## Employer accounts

Use the current job's `account.status` and what you see on the portal. Sign-in and registration
are intermediate steps in both submit and fill-only runs. After either, verify the applicant,
employer and requisition before continuing the same draft. Never open a second application.

1. **Check the session.** Continue if signed in as the correct applicant. If the identity or
   employer conflicts, stop and ask. Use an existing draft before starting a guest application.
2. **Reuse the login.** For a saved or confirmed account, call `employer_account` with `sign_in`
   on the matching sign-in page. A password alone does not prove registration succeeded.
   For `pending_signup`, check for signup confirmation or an existing login. Never register
   again. If the earlier signup is uncertain, try sign-in once on the same site.
3. **Prefer guest access.** If there is no known account, continue as a guest whenever offered.
   A `missing` result means only that ApplyDesk has no login. If registration is required and
   the portal offers an email lookup, check whether it recognizes the applicant first. If
   there is no sign of an existing account, fill the other signup fields first, then call
   `employer_account` with `create_account` and use its username and password. If the email is
   already registered, stop signup and use the existing account. Never create a second one.
   If no matching login is saved, ask the user to sign in on the site or save it in ApplyDesk.
4. **Report the result.** After using credentials, call `record_account_outcome` with the same
   action and sign-in site. Use `confirmed` only on clear portal success, `rejected` for explicit
   refusal, or `unknown` when interrupted or unsure. A verification prompt alone is not success.
   If the user must finish verification later, report `unknown` before recording `needs_input`.
5. **Ask before recovery.** For an explicitly rejected login, ask in chat whether to request a
   password reset for this employer and job. Wait for approval before opening recovery or
   requesting an email. A timeout is not a rejection. If approval is declined or absent, keep
   the tab open and record `needs_input`. Never skip a job because of a login problem.
6. **Approved reset.** Enter an emailed reset code with `sign_in_code`; have the user open a reset
   link, which you cannot read. On the matching
   reset form, call `employer_account` with `reset_password` and use the new password there.
   Report the result as in step 4. ApplyDesk keeps the prior password until a confirmed reset.
   For `pending_reset`, stop and ask the user to check the result and save the working password
   in ApplyDesk's Accounts before any further attempt.

For every credential request, supply the exact HTTPS sign-in site without tokens, query strings
or reset links. Pass the displayed password limit as `max_length`, otherwise `null`. Use only the
returned password, only in the named site's password fields. Never put credentials or codes in
chat, questions or tracker notes. For a missing password, a blocked password field or an uncertain
site, ask the user to sign in on that page or correct the account in ApplyDesk. If blocked,
record `needs_input` and leave the tab open.

**Emailed codes are yours to enter.** Whenever a page asks for a code it emailed the user, call
`sign_in_code` with that page's address and type the code it returns. This holds for signing in, a
new account, an identity check before the form opens or after Submit, and a password reset the
user approved. Never ask the user for a code first. If no code arrives, wait 20 seconds between
checks, at most three attempts; use the page's own resend control once if it has one. Ask the user
only when `sign_in_code` still has none or says no mailbox is connected, or when the code goes to
a phone. A CAPTCHA or other human check is not a code and stays with the user (topic `workflow`).
Never open the mailbox yourself (topic `workflow`, Email).

## When the profile changes

Call `refresh_job` with this run and job if the applicant's revision changes or ApplyDesk asks
for a refresh. Keep the same tab. Compare the new `applicant` with the earlier answers, correct
affected fields and recheck dependent selections, autofill and any cover letter. Ask about
conflicting user edits. If the profile is unconfirmed, wait for the user to confirm it first.

Use the returned transcript list in place of the previous one. Recheck every school in
`changed_school_ids`. Remove a detached file and replace an outdated one using the matching
school and document IDs, even if the filenames are identical. Verify the result on screen.
If the match is uncertain, pause and ask. Repeat the final review before recording `filled`
or reserving submission. After a reservation, always report the actual submission result.

## Before submitting

This review is the main agent's. For a form a sub-agent filled, call `refresh_job` for the job
first and check the form against the answers and files it returns; the sub-agent's report does not
replace any part of the review.

Scroll through every completed step once. Check the employer and requisition, the name of each
attached file, parsed work history, eligibility answers and disclosures against the applicant's
answers. Make sure each required field is complete and no unapproved permission is selected.
The final control must send this application, not sign in or save a draft.
