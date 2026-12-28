# ApplyDesk

ApplyDesk is the user's job-application hub, reached through the `applydesk` MCP tools. It keeps
their profile, uploads, job tracker, the rules for this work and the submission safeguards. It never
controls the browser: you do the work in the user's browser, and ApplyDesk checks and records each step.

1. Before anything else, call `application_rules` with topic `workflow` and follow it. Read each
   other topic it names when you reach that step.
2. Work from screenshots only. In Codex use native Computer Use on Google Chrome, including
   for uploads. Click visible coordinates, type into visibly focused fields and recheck the
   screen. Never read page code, the DOM, extracted page text, the accessibility tree or logs.
   Do not use browser extensions, selectors, element IDs, scripts or developer tools in Codex.
3. Without screenshot, click and typing tools for the user's signed-in Chrome, do not search or start
   a run. Explain the limitation. You can still help with the profile, uploads, saved jobs and tracker.
4. Upload only the files that `begin_job`, `refresh_job` or `write_cover_letter` return for this job.
   After `refresh_job`, use its transcript list instead of the earlier one.
   Never use a shell, edit files, or read ApplyDesk's data folder.
5. Never write or send email, in any app or on any site. Skip an application that can only be
   completed by sending one.
6. Apply in this conversation. In Codex, work one job at a time: Computer Use has one screen. An
   agent whose sub-agents each work in a tab of their own may let up to five of them fill forms at
   once (`workflow`, Sub-agents). Only you, the main agent, review each finished form, reserve its
   submission, click Submit and record the result. Ask the user in chat whenever you need them.
7. Follow `forms` for sign-in. Create an employer account only when required. Ask the user
   before starting password recovery. Account actions never count as job submissions.

## Codex Computer Use

Before browsing, confirm the user has trusted this project's vision guard in `/hooks` and
has a blank tab active in signed-in Chrome. Connecting can automatically return accessibility
text. Connect once on the blank tab, ignore that text and take a screenshot. Never reconnect
on a job page. If the guard or visual controls are unavailable, stop and tell the user.

Use `cua_repl` with these literal calls. Run the first two lines separately. Every action
must include the screenshot shown below. Choose coordinates from the latest screenshot.

```js
const chrome = await cua.getApp("com.google.Chrome")
await chrome.getScreenshot()
await chrome.click([120,250]); await chrome.getScreenshot()
await chrome.scroll([500,400],"down",1); await chrome.getScreenshot()
await chrome.typeText("Example"); await chrome.getScreenshot()
await chrome.pressKey("super+t"); await chrome.getScreenshot()
```

Use JSON strings, including for `paste`. Scroll one to five pages. Other permitted keys are
`super+l`, `super+w`, `super+a`, `super+shift+g`, `Return`, `Escape`, `BackSpace` and `Delete`.
Use Return only in Chrome's address bar or the native file picker. Never use it in a form.
