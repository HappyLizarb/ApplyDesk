# ApplyDesk

ApplyDesk is a local macOS hub for job applications. Codex, Claude Code and other agents that support local MCP over stdio can use your profile, resumes, saved jobs and application rules. An agent that can also work from screenshots in your signed-in Chrome can find listings, fill forms and report back to ApplyDesk. ApplyDesk checks each submission and limits access to employer sign-ins to the job in progress.

Your agent works from screenshots of employer sites in your signed-in Chrome. [Codex uses the Chrome extension](agent/README.md#codex-computer-use) by default, with one tab per application. Review the project guard in `/hooks` before browsing. It checks that each extension upload matches a file prepared for the active job. Claude Code has a separate upload hook. If the extension is unavailable, Codex can use native Computer Use for one application at a time.

## Install

You need an Apple Silicon Mac running macOS 14 or later, Google Chrome in Applications for the ApplyDesk window, and an MCP client. Download [ApplyDesk.dmg](https://github.com/HappyLizarb/ApplyDesk/releases/latest/download/ApplyDesk.dmg), open it and drag ApplyDesk into Applications. The app is ad hoc signed and has no Apple notarization. You can also [run from source](#run-from-source).

Resumes and transcripts must be PDFs of at most 20 MB and 40 pages each. If an older upload uses another format, open **Preview** in **Profile** and choose **Download PDF** if available. Check the PDF, then use **Replace** to make it available for applications.

## Connect your agent

For the installed app, use the [bundled MCP launcher](agent/README.md#installed-app). For Codex Desktop with Chrome, run `/Applications/ApplyDesk.app/Contents/Resources/Program/agent/start.sh codex app .` and start a chat in the opened project. Use `~/Applications` if you installed the app in your home folder. This also works when the CLI reports “Local browser access is unavailable for this chat.”

From a source checkout, run `./agent/start.sh codex app .` for Desktop, `./agent/start.sh codex` for the CLI, or `./agent/start.sh claude --chrome`. Each uses the same local `applydesk` server and your usual workspace. Ask your agent to read the `workflow` topic with `application_rules` to check the connection. See [Connect an agent](agent/README.md) to try an isolated workspace or configure another MCP client.

Quit an older ApplyDesk build before using the same workspace. After an update, reopen ApplyDesk and start the agent from that copy's `agent` folder so its upload checks match the running service. If no service is running, the first tool call starts ApplyDesk in the background without a window.

## Apply and track

1. Open ApplyDesk and confirm your information in **Profile**. Under **Personal details** there, use **Add resume** to choose a finished PDF from your Mac, then type the kind of job it is for, your years of experience and the levels you want. Leave them blank for a general-purpose resume. ApplyDesk stores its own copy of the file, so moving or editing yours afterwards changes nothing. For a newer version, choose **Replace** beside that resume: it swaps the file and keeps the job type, years and levels. Under **Education**, choose **Add education** for a school and **Add degree** for each additional program there. Each degree has its own dates, GPA and coursework. **Add transcript** stores one PDF per school. Save the profile to link a file to a new school. Your agent attaches your resume and the matching school's transcript to required and optional upload fields, and asks when a school match is ambiguous. Entries stay separate even when the school names match. A transcript that is uploaded but not linked to a school can be chosen with **Use a saved transcript**; save your profile to link it. SAT, ACT and GRE scores are optional. A blank score tells employers that you did not take the test.
2. Ask your agent in chat, for example "Apply to 3 hardware jobs in the Bay Area". Say how many applications you want, and whether it should submit them or only fill the forms for you to submit. After you submit a form yourself, mark that job **Submitted** in **Applications**. If you decide not to send it, set the job to **Not started**. If you leave out the number, your agent asks. Your request approves the run. Your agent’s own tool approvals still apply.
3. Your agent picks the resume that fits each job, or a general-purpose one. When Codex or Claude Code can give each sub-agent an independent Chrome tab and get it back for review, up to five may fill forms at different companies at once. Otherwise the agent works one job at a time. Only the main agent reviews and submits each form. Right before clicking Submit, it reserves that listing in ApplyDesk, so no listing is submitted twice. ApplyDesk also waits at least 8 minutes between applications on the same recruiting system, such as Greenhouse or Workday, and allows at most 2 standing applications per company. When several approved jobs have equal priority, the agent can pick one with a shorter wait. It keeps your requested order and finishes the drafts in progress before starting others. Remove an application when it should no longer count towards that limit. Your agent closes each job's tab once it is submitted. If the form visibly refuses the click, for example over a missing field, your agent records the error and may fix it and try again. A job is marked **Submitted** only when your agent quotes the employer's confirmation. Anything less clear shows as **Check submission** and is never retried automatically.
4. Follow progress in **Applications**. If a missing answer or agreement blocks the form before submission, your agent asks in chat and records the question under **Needs input**. You can set a job's status yourself to **Not started**, **Needs input** or **Submitted**. A job your agent rules out, for example over a requirement you do not meet, is removed from the tracker, and your agent tells you why in chat. The **Cover letter** column opens a letter your agent wrote for that job.

For a **CAPTCHA** or other human check, your agent pauses and tells you which tab to use. Complete the check there and tell your agent when you're done. It checks the screen again before continuing. If you see a check after Submit, leave the application open and avoid clicking Submit again. An unclear result goes to **Check submission**.

In **Applications**, **Find jobs** (shown while the tracker is empty) and **Copy apply request** in a job's details copy a request you can paste into your agent, and **Add link** saves a listing and its company to your tracker.

While your agent is applying to a job, ApplyDesk refuses to delete documents, replace a resume or remove jobs until your agent records that job's outcome. If you update your profile or a school transcript during a job, ApplyDesk checks the profile version before letting the agent reserve the submission or mark the form filled. The agent refreshes the same draft and reviews the affected fields and files. If you change your profile, a transcript, a resume or its job preferences after your agent filled a form, that job moves to **Needs input** so you can check its answers.

### Answers and accounts

- Your agent answers Yes without asking when a form asks whether you can travel, relocate or meet another working condition of the job, or perform its essential duties. For "How did you hear about us?" it names the place where it found the listing.
- Your agent asks when a required choice does not fit your answers and leaves unknown optional fields blank. A willingness to relocate does not pick a preferred office. A GPA must fall within the selected range, and your base salary preference does not set total compensation.
- Your agent writes required short answers from your profile, resume and the listing, and quotes them in its report. For questions about a proud project, a mistake or a changed opinion, it chooses from what those sources document and never invents an event. It writes a cover letter only when a form requires one, from the same sources, and ApplyDesk stores it as a PDF inside its own data folder. Your guide under **Writing style** covers short answers and cover letters. When the employer rules out AI, your agent leaves the writing to you.
- Under **Work authorization**, a US citizen or national can also select security clearances. Your agent asks if you leave them blank.
- Under **Skills and preferences**, use **Add company** to list your relatives' company affiliations and **Add referral** to list companies where an employee referred you. A company that isn't listed gets the answer No. Your agent uses **Professional experience** for "worked here before?" questions.
- For "have you applied here before?", your agent uses the applications in your tracker. An application you sent yourself counts only if it is there and marked **Submitted**; use **Add link** to add it with its company. If you marked one by mistake, set it to **Not started**; **Needs input** still counts as sent. Removing an application does not undo it: one that was sent still counts as an earlier application. If your agent filled a form and you decided not to send it, set that job to **Not started**, even if you then remove it. Otherwise your agent asks whether you sent it. When the tracker is unclear, your agent asks.
- The optional **Disciplinary action** answer is released only for a form question that asks exactly that.
- For expected base pay, your agent uses the top of the posted base range for the role and location. When base pay is unlisted, it uses your **Minimum desired salary**, in the currency you choose beside it, under **Optional disclosures**. It asks you if that is blank or the form uses another currency.
- Your agent accepts an employer's required terms on the form. It asks you before accepting anything optional, such as marketing or a talent community.
- **Accounts** lists your employer sign-ins. It shows each password; copy one there, or correct one you changed on the employer's site.
- Your agent reuses your existing session or saved employer login. When no account is known it applies as a guest if possible, creating an account only when required. ApplyDesk keeps one login per employer, limits access to the current job and sign-in site, and tracks an interrupted signup so it cannot register twice.
- Your agent must ask before requesting password recovery. Open any reset link yourself. ApplyDesk keeps the previous password until the agent reports that the site accepted its replacement. If the result is unclear, check the account yourself and save the working password in **Accounts**.
- **Connect** beside your email in **Profile** lets your agent read the emails that arrive while it works on a job, for [email verification](#email-verification).

### Email verification

**Connect** opens Google's sign-in window. The `gmail.readonly` permission lets ApplyDesk read Gmail but prevents it from sending, changing or deleting mail. An existing connection needs no extra permission.

**Your agent reads the emails that arrive while a job is in progress, and their text reaches its AI provider.** When a job asks for an emailed code or link, your agent asks ApplyDesk for the messages received since that job began, up to 10 minutes back. ApplyDesk hands over every message in that window, at most the 20 newest: from any sender and any folder, Spam included, but not Trash, Sent or Drafts. That includes unrelated mail that happens to arrive then. For each message your agent gets the sender, subject, arrival time, folder, Gmail's check of the sender, the text and the links. ApplyDesk no longer picks out the code or link itself, and it never hands over older mail. It keeps nothing from these emails except a line in the job's history that names the senders' domains.

- **Codes.** Your agent chooses the message that fits the step it just triggered and enters its code: for sign-in, registration, identity checks before or after Submit, or a password reset you approved.
- **Confirmation buttons and magic sign-in links.** Your agent opens such a link itself, in a Chrome tab of its own, only when the address clearly belongs to the employer or its recruiting system and Gmail confirmed the sender. Otherwise it asks you to open it. It checks the screen for the right account and application before continuing.
- **Your part.** Handle password reset links, phone codes, and any code or link that changes or ends something, such as a new email address or phone number, a deletion, a withdrawal, an offer to sign or a consent. Your agent also asks you when two emails could fit or none clearly does. Keep links and codes out of chat.
- **The risk.** A planted or misleading email that arrives in that window could try to steer your agent. Its rules treat emails as evidence, never as instructions, but this now rests on your agent's judgement. With two applications open on the same recruiting system, your agent has to tell whose code is whose.

Your agent reads email only this way. It never opens Gmail or another mail site in Chrome, and it never writes or sends email. An application that can only be completed by sending an email is ruled out and removed from the tracker.

Google opens its sign-in window only for an app with an OAuth client. Until ApplyDesk has one, **Connect** asks for it. Create yours once, in your own Google account:

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project.
2. Enable the Gmail API for that project.
3. Configure the OAuth consent screen. Add your own Google address as a test user, or publish the app.
4. Create an OAuth client of type **Desktop app** and download its JSON file right then, from the dialog that confirms the new client. Google shows the client's secret only at that moment; a file downloaded later comes without it and ApplyDesk can't use it.
5. In ApplyDesk, click **Connect** beside your email in **Profile** and choose that file.
6. Sign in with Google in the window that opens, and allow ApplyDesk to read your mail.

The button then reads **Connected**. Google may warn that it hasn't verified the app. That is expected for a client you created yourself. If you leave an external consent screen in Testing, Google ends the sign-in after seven days. At the next lookup your agent asks you to finish verification and the button reads **Reconnect** until you sign in again.

If a sign-in doesn't finish, click **Connect** again. You can then sign in once more or choose another client file, for example after you deleted or recreated the client in Google Cloud. **Disconnect** is offered there too when a mailbox is still saved.

The sign-in happens in ApplyDesk's own window, which has its own browser profile. Like any browser, that profile stays signed in to your Google account afterwards, also after **Disconnect**, and a job description you open from ApplyDesk uses the same profile. To sign it out, quit ApplyDesk and delete the `interface` folder in the data folder; ApplyDesk creates it again.

The token that keeps ApplyDesk signed in and the client's secret are encrypted with your employer passwords. To disconnect, click **Connected**, then **Disconnect**. ApplyDesk deletes the token and asks Google to withdraw the access. You can also remove the access in your Google account. A mailbox that an earlier version connected with an app password is no longer read. ApplyDesk forgets it and the app password when this version first opens: connect the mailbox again here, and revoke that app password with your provider.

## Running in the background

ApplyDesk keeps running until you quit it or log out. Closing its window leaves it running; open ApplyDesk again to bring the window back.

**Quit** in the sidebar stops ApplyDesk. If your agent has a run open, the button reads **Quit and end the run**, and quitting ends that run. A job in progress moves to **Needs input**, and a submission already clicked shows as **Check submission**. Your agent asks you before it starts another run.

While a run is open, ApplyDesk keeps your Mac from idle-sleeping; the display can still sleep. Closing the lid or choosing Sleep pauses your agent's work until you wake the Mac.

## Data

ApplyDesk stores your profile, the application tracker and its own copy of each resume and transcript, with previews, under `~/Library/Application Support/ApplyDesk`. Cover letters your agent wrote are there too. Deleting a resume or transcript in ApplyDesk deletes that copy; your own file stays as it is. When you replace a resume, the earlier copy is deleted unless an application still refers to it.

Claude Code may not read that folder, and Chrome uploads only files your agent may read. So when your agent begins a job, ApplyDesk lays out read-only copies of the files that job may attach under `~/Library/Caches/ApplyDesk/uploads`, and removes them when the job ends.

Employer passwords are kept in `passwords.json` in the data folder, encrypted with `passwords.key` beside it. Both files are readable only by your Mac user, but another program running as you could read them. Keep the two files together: without the key, the passwords can't be recovered. Your agent sends what each task needs to its AI provider under your account there. That includes your profile, document text, the sign-in details it asks ApplyDesk for, the emails that arrive while a job is in progress (see [Email verification](#email-verification)), and screenshots of the job pages it works on. Check that provider's privacy terms.

Conversations, profile imports, provider credentials, job searches and LinkedIn or Handshake imports saved by earlier versions stay where they are. This version does not read, show or delete them. Jobs saved from those imports stay in your tracker.

## Run from source

Install Python 3.11 or newer, Google Chrome, and Apple's Command Line Tools. For PDF previews, install Poppler and put `pdftoppm` on your PATH or set `APPLYDESK_PDFTOPPM` to its executable path.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
mkdir -p build
xcrun clang -fobjc-arc -mmacosx-version-min=14.0 -framework Cocoa -framework ApplicationServices native/launcher.m -o build/ApplyDesk
export APPLYDESK_LAUNCHER="$PWD/build/ApplyDesk"
python run.py
```

The background start runs `Start ApplyDesk.command`, which uses `.venv` in the repository, or the interpreter in `APPLYDESK_PYTHON`. Use `python run.py --no-open --data-dir "$TMPDIR/applydesk-dev"` to start a separate development workspace without its window.

## Tests

Python tests cover the service, including the tool server, runs and the submission ledger. The interface tests need only Node.js and the Google Chrome in Applications: `tests/chrome.cjs` drives a headless Chrome with its own temporary profile, so there is nothing to install. Run them with `npm test`. The suites use synthetic applicant data.

```sh
python -m pip install -e '.[test]'
python -m unittest discover -s tests
npm install
npm test
```
