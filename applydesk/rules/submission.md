# Submitting once

Each listing gets one submission, ever. ApplyDesk keeps the ledger and the run's count; you make
the one click.

ApplyDesk also spaces applications out, so employers and their systems are not flooded:

- **One application per platform every 8 minutes.** A platform is the recruiting system behind the form,
  such as Greenhouse, Lever, Ashby or Workday, across all employers. `begin_job` gives the platform and
  the seconds left. While you wait, search for and save other listings, or prefer a next job on another
  platform. Then take a new screenshot of the finished form, check it, and reserve.
- **At most 2 standing applications per company.** `begin_job` refuses a third. An application stops
  counting when the user removes it or marks it Skipped.
- **Stop when a site objects.** If a site says there are too many applications, or reports unusual or
  automated activity, stop applying on that platform for the rest of the run and tell the user what it said.
  Never try to get around it.

1. Finish the review in `forms`. Call `reserve_submission` immediately before clicking. If it is
   refused, do not click: the listing was already attempted, the count is used up, or it is too soon.
2. Click the form's final submit control once. Never click it again for this listing.
3. Take a screenshot and read the result, waiting while the page visibly shows sending or
   loading. If the employer now asks for an emailed code, it wants to know that a person is
   applying: ask the user to enter it in the open form, and read the result again. Then call
   `record_submission`:
   - `submitted` only for an explicit employer confirmation that this application was received.
     Quote the new visible confirmation text exactly. A click, a missing error, a saved draft,
     account creation or an uploaded resume is not a confirmation.
   - `not_sent` only when the same form visibly refused to send, with a new required-field or
     validation error. Quote that error. The slot comes back: fix the field, then reserve again,
     or record `needs_input`.
   - `unknown` for anything else: a network error, a blank or changed page, or a verification
     code the user cannot enter. Quote what you see, or leave the quote empty. Tell the user to
     check the employer's site and their email. Never retry it.
4. After `submitted`, close the job's tab. After `unknown`, leave it open and tell the user which tab
   to check (topic `workflow`, Tabs).
