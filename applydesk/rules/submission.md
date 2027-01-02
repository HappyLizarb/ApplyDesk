# Submitting once

Each listing gets one submission, ever. ApplyDesk keeps the ledger and the run's count; you make
the one click. Only the main agent submits: a sub-agent that filled a form never reserves, clicks
the final control or records a submission (topic `workflow`, Sub-agents).

ApplyDesk also spaces applications out, so employers and their systems are not flooded:

- **One application per platform every 8 minutes.** A platform is the recruiting system behind the form,
  such as Greenhouse, Lever, Ashby or Workday, across all employers.
- **Before choosing the next job**, honor the user's requested jobs, count, order and priorities. Use
  timing only to break ties between equally preferred, approved jobs in a submit run. For a tie, check
  `workspace_overview` again if you have submitted since the last check. Compare each job's `pace.platform`
  and `pace.seconds_until_submission_allowed` and prefer a shorter wait. Zero means only that the
  platform wait was over at that check. Screen each job as usual. Ignore timing in fill-only runs.
- **Finish the jobs in progress.** Up to five forms may be filled at once, but each submission still
  waits its turn: finished forms on one platform go out eight minutes apart, so with a tie prefer jobs
  on different platforms. `begin_job` gives a fresh wait. If time remains after a form is checked,
  keep that draft open; meanwhile you may check or submit a job on another platform. Never skip a
  job just to avoid waiting. Take a new screenshot of the finished form after the wait, check it,
  then call `reserve_submission` for the final check.
- **One submission at a time.** Record the result of one click before you reserve the next.
  `reserve_submission` refuses while another job's submission is reserved.
- **At most 2 standing applications per company.** `begin_job` refuses a third. An application stops
  counting when the user removes it.
- **Stop when a site objects.** If a site says there are too many applications, or reports unusual or
  automated activity, stop applying on that platform for the rest of the run and tell the user what it said.
  Never try to get around it.

1. Finish the review in `forms` yourself, also for a form a sub-agent filled. Call
   `reserve_submission` immediately before clicking. If it is refused, do not click. Follow the reason given. For a profile change, call `refresh_job`,
   review the draft again and reserve only when the updated form is ready.
2. Click the form's final submit control once. Never click it again for this listing.
3. Take a screenshot and wait for the page to finish sending or loading. Keep the reservation
   while verifying. Follow "Email verification" in `forms` for an emailed code, confirmation
   button or magic sign-in link (`recent_mail`). Leave any link that submits, signs or
   grants consent to the user. For a CAPTCHA, keep the tab open, ask the user to complete it and
   wait for their reply (topic `workflow`). Take a fresh screenshot of the result. Never
   click Submit again or record `needs_input` while reserved. Call `record_submission` once
   with the outcome that matches the screen.
   - `submitted` only for an explicit employer confirmation that this application was received.
     Quote the new visible confirmation text exactly. A saved draft, uploaded resume, account
     verification, an email or an opened email link cannot establish receipt.
   - `not_sent` only when the same form visibly refused to send, with a new required-field or
     validation error. Quote that error. The slot comes back: fix the field, then reserve again,
     or record `needs_input`.
   - `unknown` for anything else, including unresolved verification, a network error or a blank
     page. Quote what you see without secrets, or leave the quote empty. Tell the user to
     check the employer's site and their email. Never retry it.
4. After `submitted`, close the job's tab. After `unknown`, leave it open and tell the user which tab
   to check (topic `workflow`, Tabs).
