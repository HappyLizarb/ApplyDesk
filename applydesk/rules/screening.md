# Screening a job

Screen each job against the profile and the user's request before saving it, and again before
applying if the listing may have changed; `read_job` returns a saved one. Do not save a listing with a
clear conflict. For a saved job, outcomes are recorded after `begin_job`: `skipped` with the reason (quote
the conflicting requirement) for a clear conflict, and `needs_input` with the exact question when
required information is missing. If `begin_job` refuses a job because of the company limit, leave it and
choose another.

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
- A required cover letter, or a required document other than the resume, needs the user. For a
  transcript, first check whether one is saved: `transcript_id` in the profile is its document ID.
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
- Process restrictions count only when unresolved: limits on applying to affiliated employers,
  prior-application rules, and a required start before the user's confirmed availability.
