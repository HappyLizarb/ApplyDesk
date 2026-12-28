# Screening a job

Screen each job against the profile and the user's request before saving it, and again before
applying if the listing may have changed; `read_job` returns a saved one. Do not save a listing with a
clear conflict. For a saved job, outcomes are recorded after `begin_job`: `skipped` with the reason (quote
the conflicting requirement) for a clear conflict, and `needs_input` with the exact question when
required information is missing. ApplyDesk removes a skipped job from the tracker and never offers it
again, so skip only for a clear conflict. If `begin_job` refuses a job because of the company limit,
leave it and choose another.

## Qualifications

Read the complete description. Check mandatory years of professional work experience,
citizenship, work authorization and security clearance against the profile and the user's
explicit answers.

- Coursework and projects do not count as professional years unless the listing explicitly
  accepts them.
- Keep preferred criteria separate from required ones. Only required ones can rule a job out.
- Assume skills and types of hands-on experience the profile does not list. Never use that
  assumption to waive required years or eligibility.
- Leave out checks the employer runs later as a condition of employment, such as a future
  background or motor-vehicle-records check. Do evaluate current requirements stated
  separately, such as a valid license or proof due with the application.
- Degrees: for a graduate or new-grad role, assess the degree against the intended start date
  and the stated graduation window. A future graduation is not an awarded degree, but it is not
  a conflict when the role accepts that cohort.
- A required file without a verified Profile match needs the user, except a cover letter, which
  you write (topic `facts`). For a transcript, check the relevant school's `transcript_id` in
  `read_profile` education rows. Degrees sharing a `school_id` use one transcript. Never group
  entries by name alone. Match the ID to the filename in `workspace_overview`. Ask the user if the
  school or file is unclear.
- Never invent answers, facts, years, credentials or clearance.

## Work eligibility

Work eligibility is outside the skills assumption. Use only the user's confirmed self-reported
authorization, immigration status and restrictions.

- Skip a job only for an explicit condition that clearly conflicts with those answers, and
  quote it.
- Do not infer citizenship from "no sponsorship", current authorization from a status label, or
  future sponsorship from today's answer.
- US-person, export-control, ITAR/EAR and clearance wording does not by itself mean
  citizen-only.
- Do not treat F-1 OPT, STEM OPT or CPT as a blanket exclusion. Use the user's entered
  restrictions, and do not invent visa rules or durations.
- Keep unclear listings and ask the user before going further.
- Never infer immigration facts from resumes, names, locations or nationality.

## Matching the request

- Job types and levels saved on resumes are defaults, not required lists. Keep each role preference
  paired with its own years and sought levels; levels describe desired roles, not past
  seniority.
- Apply hard role, seniority, employment-type and other exclusions only when the user made them
  explicit.
- Respect the run's locations through the job's location or remote availability. With
  Anywhere, location is no reason to skip.
- Only concrete conflicting requirements are reasons to skip. An unopened form or an unstated
  start day is not.
- A job that can only be applied to by sending an email is the one other reason: you never send
  email (topic `workflow`, Email). Do not save such a listing, and for a saved one record `skipped`
  and quote the instruction.
- References are the other process reason. The user does not give references with an application.
  Do not save a listing that says references, referees' contact details or reference letters must
  come with the application. For a saved job, when the listing says so or the form requires them
  before it can be sent, record `skipped` and quote the requirement. A statement that references
  are checked later, a Yes/No "may we contact this employer?" and an optional references section
  are not reasons: leave an optional section empty.
- Process restrictions count only when unresolved: limits on applying to affiliated employers,
  prior-application rules, and a required start before the user's confirmed availability.
