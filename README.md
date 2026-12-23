# ApplyDesk

ApplyDesk is a local macOS hub for job applications. Codex, Claude Code and other agents that support local MCP over stdio can use your profile, resumes, saved jobs and application rules. An agent that can also work from screenshots in your signed-in Chrome can find listings, fill forms and report back to ApplyDesk. ApplyDesk checks each submission and limits access to employer sign-ins to the job in progress.

ApplyDesk leaves employer sites to your agent. The shared rules require screenshots and visible controls so hidden fields stay untouched. An agent may look up the resume upload field only when its upload tool requires a reference. Claude Code has extra browser restrictions and a hook that checks uploads against saved resumes. With other agents, review each upload yourself.

## Install

You need an Apple Silicon Mac running macOS 14 or later, Google Chrome in Applications for the ApplyDesk window, and an MCP client. Download [ApplyDesk.dmg](https://github.com/HappyLizarb/ApplyDesk/releases/latest/download/ApplyDesk.dmg), open it and drag ApplyDesk into Applications. The app is ad hoc signed and has no Apple notarization. You can also [run from source](#run-from-source).

## Connect your agent

For the installed app, use the [bundled MCP launcher](agent/README.md#installed-app). From a source checkout, run `./agent/start.sh codex` or `./agent/start.sh claude --chrome`. Both use the same local `applydesk` server and your usual workspace. Ask your agent to read the `workflow` topic with `application_rules` to check the connection. See [Connect an agent](agent/README.md) to try an isolated workspace or configure another MCP client.

Quit an older ApplyDesk build before using the same workspace. If no service is running, the first tool call starts ApplyDesk in the background without a window.

## Apply and track

1. Open ApplyDesk and confirm your information in **Profile**. Under **Personal details** there, use **Add resume** to choose a finished PDF or DOCX from your Mac, then type the kind of job it is for, your years of experience and the levels you want. Leave them blank for a general-purpose resume. ApplyDesk gives your agent that exact file from its location. If you move or edit the file, choose it again. An optional transcript goes under **Education**. So do optional SAT, ACT and GRE scores. A blank score tells employers that you did not take the test.
2. Ask your agent in chat, for example "Apply to 3 hardware jobs in the Bay Area". Say how many applications you want, and whether it should submit them or only fill the forms for you to submit. After you submit a form yourself, mark that job **Submitted** in **Applications**. If you leave out the number, your agent asks. Your request is the approval; there are no extra dialogs.
3. Your agent applies to one job at a time and picks the resume that fits the job, or a general-purpose one. Right before clicking Submit, it reserves that listing in ApplyDesk, so no listing is submitted twice. ApplyDesk also waits at least 8 minutes between applications on the same recruiting system, such as Greenhouse or Workday, and allows at most 2 standing applications per company. Your agent closes each job's tab once it is submitted. Remove an application or mark it **Skipped** when it no longer counts. If the form visibly refuses the click, for example over a missing field, your agent records the error and may fix it and try again. A job is marked **Submitted** only when your agent quotes the employer's confirmation. Anything less clear shows as **Check submission** and is never retried automatically.
4. Follow progress in **Applications**. When your agent needs you (a missing answer, a verification code, an extra agreement, a CAPTCHA), it asks in chat, and the job shows **Needs input** with the question.

In **Applications**, **Find jobs** (shown while the tracker is empty) and **Copy apply request** in a job's details copy a request you can paste into your agent, and **Add link** saves a listing and its company to your tracker.

While your agent is applying to a job, ApplyDesk refuses to delete documents or remove jobs until your agent records that job's outcome. If you change your profile, transcript or a resume's job preferences after your agent filled a form, that job moves to **Needs input** so you can check its answers.

### Answers and accounts

- Your agent answers Yes without asking when a form asks whether you can travel, relocate or meet another working condition of the job, or perform its essential duties. For "How did you hear about us?" it names the place where it found the listing.
- Your agent writes required short answers from your profile, resume and the listing, and quotes them in its report. For questions about a proud project, a mistake or a changed opinion, it chooses from what those sources document and never invents an event. It follows your guide under **Writing style**, and leaves the answers to you when the employer rules out AI.
- Under **Work authorization**, a US citizen or national can also select security clearances. Your agent asks if you leave them blank.
- Under **Skills and preferences**, use **Add company** to list your relatives' company affiliations and **Add referral** to list companies where an employee referred you. A company that isn't listed gets the answer No. Your agent uses **Professional experience** for "worked here before?" questions.
- For "have you applied here before?", your agent uses the applications in your tracker. An application you sent yourself counts only if it is there and marked **Submitted**; use **Add link** to add it with its company. If you marked one by mistake, set it to **Not started**; **Skipped** and **Needs input** still count as sent. When the tracker is unclear, your agent asks.
- The optional **Disciplinary action** answer is released only for a form question that asks exactly that.
- For expected base pay, your agent uses the top of the posted base range for the role and location. When base pay is unlisted, it uses your **Minimum desired salary** in US dollars under **Optional disclosures**. It asks you if that is blank or the form uses another currency.
- Your agent accepts an employer's required terms on the form. It asks you before accepting anything optional, such as marketing or a talent community.
- **Accounts** lists your employer sign-ins. It shows each password; copy one there, or correct one you changed on the employer's site.
- ApplyDesk keeps one account per employer, with a unique generated password saved in the app. Your agent receives it only for the job in progress and only on that employer's sign-in site. For a password reset, your agent asks you for the reset email or code.
- **Connect** beside your email in **Profile** lets your agent read sign-in codes. See [Email sign-in codes](#email-sign-in-codes).

### Email sign-in codes

ApplyDesk can connect to Gmail, iCloud, Fastmail, Yahoo, Zoho or another IMAP mailbox with an app password that you create with your provider. Outlook and Hotmail no longer accept app passwords. ApplyDesk opens the inbox read-only and looks only when your agent is on the sign-in page of an employer account saved in ApplyDesk. It reads mail from that site received in the last 10 minutes and gives your agent only the code, and only when the email clearly says that it is for signing in to that employer. Codes for new accounts, for password changes, or for proving that a person is applying stay with you, and so does any code that ApplyDesk can't place. Your agent then asks you for it.

The app password is encrypted with your employer passwords. It may allow more than reading, so revoke it with your provider when you no longer need it.

## Running in the background

ApplyDesk keeps running until you quit it or log out. Closing its window leaves it running; open ApplyDesk again to bring the window back.

**Quit** in the sidebar stops ApplyDesk. If your agent has a run open, the button reads **Quit and end the run**, and quitting ends that run. A job in progress moves to **Needs input**, and a submission already clicked shows as **Check submission**. Your agent asks you before it starts another run.

While a run is open, ApplyDesk keeps your Mac from idle-sleeping; the display can still sleep. Closing the lid or choosing Sleep pauses your agent's work until you wake the Mac.

## Data

ApplyDesk keeps each selected resume in place. It stores previews, file references and the application tracker under `~/Library/Application Support/ApplyDesk`. Removing a linked resume from ApplyDesk leaves your own file in place.

New employer passwords are kept in `passwords.json` in that folder, encrypted with `passwords.key` beside it. Both files are readable only by your Mac user, but another program running as you could read them. Keep the two files together: without the key, the passwords can't be recovered. Accounts saved by earlier versions stay in macOS Keychain until their password changes. Your agent sends what each task needs to its AI provider under your account there. That includes your profile, document text, the sign-in details and codes it asks ApplyDesk for, and screenshots of the job pages it works on. Check that provider's privacy terms.

Conversations, profile imports, provider credentials, job searches and LinkedIn or Handshake imports saved by earlier versions stay where they are. This version does not read, show or delete them. Jobs saved from those imports stay in your tracker.

## Run from source

Install Python 3.11 or newer, Google Chrome, and Apple's Command Line Tools. Document previews use LibreOffice and Poppler. Make `soffice` and `pdftoppm` available on your PATH or set `APPLYDESK_SOFFICE` and `APPLYDESK_PDFTOPPM` to their executable paths.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
mkdir -p build
xcrun clang -fobjc-arc -mmacosx-version-min=14.0 -framework Cocoa -framework ApplicationServices -framework UniformTypeIdentifiers native/launcher.m -o build/ApplyDesk
export APPLYDESK_LAUNCHER="$PWD/build/ApplyDesk"
python run.py
```

The background start runs `Start ApplyDesk.command`, which uses `.venv` in the repository, or the interpreter in `APPLYDESK_PYTHON`. Use `python run.py --no-open --data-dir "$TMPDIR/applydesk-dev"` to start a separate development workspace without its window.

## Tests

Python tests cover the service, including the tool server, runs and the submission ledger. Node.js and Playwright are development dependencies for interface tests. The suites use synthetic applicant data.

```sh
python -m pip install -e '.[test]'
python -m unittest discover -s tests
npm install
npm test
```
