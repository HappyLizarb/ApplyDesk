# ApplyDesk

1. Before anything else, call `application_rules` with topic `workflow`. Read and follow each
   topic it names before that step. Verify the installed vision guard is trusted in `/hooks`.
   In Cursor, follow the Cursor section below instead.
2. Use screenshots only in the user's signed-in Chrome. Never read the DOM, an accessibility tree,
   page text, page code or logs. Never use selectors, element IDs, page scripts or developer tools.
   Never use a shell, edit files, or read ApplyDesk's data folder. If the guard or visual tools
   are unavailable, stop. You can still use ApplyDesk for the profile, uploads and tracker.
3. Use only the files that `begin_job`, `refresh_job` or `write_cover_letter` return for this job.
   Recheck the latest names and paths before attaching. Never type a path on a web page.
4. Never write or send email. Read email only with `recent_mail`, as `forms` says, and never open
   a mail site. Follow `forms` for sign-in. Create an employer account only when required.
   Ask the user before starting password recovery. Stop at human checks and follow `workflow`.
5. Only the main agent reviews, reserves, submits once and records. Use a fresh screenshot after
   every action. Click only visible controls and verify focus before entering any information.
   Verify the new value before moving on. Never use Tab or press Return in a form.

## Chrome extension (default)

Use `cua_repl` with the exact patterns below, one line per call. The first two lines connect and
name the session. A worker uses the worker name below instead of the main name. Check the count
before opening tabs. Include pending workers in the 20-tab limit. Use `search` for the search tab.
Replace every sample job handle with `j` followed by the assigned job's full 32-character ID.
Keep that handle for the same job. Record the new tab ID. Use only verified HTTPS addresses.

```js
const browser = await cua.getBrowser({id:"chrome"})
await browser.nameSession("📋 ApplyDesk")
nodeRepl.write((await browser.user.openTabs()).length)
let j0123456789abcdef0123456789abcdef = await browser.tabs.new(); nodeRepl.write(j0123456789abcdef0123456789abcdef.id)
await j0123456789abcdef0123456789abcdef.goto("https://example.org/"); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.click([120,250]); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.typeText(null,"Example"); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.paste(null,"Two\nlines"); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.pressKey(null,"Escape"); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.scroll([500,400],"down",1); await j0123456789abcdef0123456789abcdef.getScreenshot()
await j0123456789abcdef0123456789abcdef.getScreenshot()
```

Choose coordinates from the last screenshot. Use JSON strings and scroll one to five pages.
Use `back()` or `reload()` with a screenshot only if safe. Use `await HANDLE.close()` for your
own completed tab. Use `await HANDLE.requestUserTakeover("captcha")` for a human check or
`"authentication"` for manual login, then stop. Keep interrupted drafts via `await HANDLE.markHandoff()`.
After context compaction or a model change run `await cua.rewriteDocumentation()` by itself first.
If a browser precondition fails, stop and follow the client's recovery instructions within the guard.

### Uploads

Read `nodeRepl.write(await agent.documentation.get("file-uploads"))` first. The file chooser
event is the only Playwright operation permitted. Replace the coordinates, job ID and path.
Click the visible upload control while waiting for that tab's chooser. In the next call use
one exact current path for that job. Verify the resulting filename in the screenshot. On
failure follow `forms`. Never choose another file or use a locator.

```js
let [pick_j0123456789abcdef0123456789abcdef] = await Promise.all([j0123456789abcdef0123456789abcdef.playwright.waitForEvent("filechooser", {timeout:10000}), j0123456789abcdef0123456789abcdef.click([120,250])]); await j0123456789abcdef0123456789abcdef.getScreenshot()
await pick_j0123456789abcdef0123456789abcdef.setFiles(["/exact/staged/path.pdf"]); await j0123456789abcdef0123456789abcdef.getScreenshot()
```

### Parallel forms

Up to five different employers at once, one worker per job. The main agent keeps the run's MCP
session and handles `begin_job`, `earlier_form`, credentials, verification, writing and all
other run calls. Workers read the rules and use only their assigned job brief. No credentials,
codes or email text in handoffs. Each worker names its session with its job handle immediately after
connecting. It opens one tab, reports that exact ID and stops before submission. To hand off,
mark the tab, stop using it and send the job ID, tab ID, files, answers and outstanding questions.
The main agent waits for release, matches the reported tab ID and group, and checks a fresh
screenshot against the employer, job and applicant. Use `refresh_job` and review the whole form.
Never guess a tab ID. If isolated handoff isn't available, work alone, one job at a time.

```js
await browser.nameSession("📋 ApplyDesk j0123456789abcdef0123456789abcdef")
await j0123456789abcdef0123456789abcdef.markHandoff()
let j0123456789abcdef0123456789abcdef = await browser.user.claimTab((await browser.user.openTabs()).find(t => t.id === "123" && t.tabGroup === "📋 ApplyDesk j0123456789abcdef0123456789abcdef")); await j0123456789abcdef0123456789abcdef.getScreenshot()
```

## Native fallback

Only if the extension is unavailable before a job, use native Computer Use alone. Never switch
routes mid-job. Confirm a blank tab is active before connecting and ignore any incidental text.
Never reconnect on a job page. Use the native picker per `forms`. Return is allowed only in
the address bar and native picker. Use literal calls, with one action and its screenshot.

```js
const chrome = await cua.getApp("com.google.Chrome")
await chrome.getScreenshot()
await chrome.click([120,250]); await chrome.getScreenshot()
await chrome.scroll([500,400],"down",1); await chrome.getScreenshot()
await chrome.typeText("Example"); await chrome.getScreenshot()
await chrome.pressKey("super+t"); await chrome.getScreenshot()
```

## Cursor

Before browsing, call `browser_tabs` from `cursor-ide-browser` with action `list`. The guard must
refuse it. If it answers, the guard is not running, so stop and tell the user.
Cursor saves a long ApplyDesk reply to a file. Read all of it in parts by line, or search it by company or ID.

Work alone, one job at a time, with the `cursor-computer-use` tools on Google Chrome. Find it with
`computer_apps` or `computer_resolve_app` and bundle ID `com.google.Chrome`. ApplyDesk's own window
is also listed as Google Chrome and the guard refuses it. If no other Chrome is listed, ask the
user to open theirs. Confirm a blank tab is active before the first action. Pass Chrome's app target and take a `computer_screenshot` after
every action. Use only `computer_click`, `computer_move`, `computer_scroll`, `computer_type`,
`computer_key` and `computer_wait`. Never use element or snapshot IDs, `computer_app_state`,
`computer_app_action`, `computer_set_value`, `computer_drag` or `computer_start_control`.

Keys are `cmd+l`, `cmd+t`, `cmd+w`, `cmd+a`, `cmd+shift+g`, `Return`, `Escape`, `BackSpace` and
`Delete`. Return is allowed only in the address bar and native picker. Text is one line at a time.
In the native picker, press `cmd+shift+g` and type the exact staged path for this job. The guard
refuses any other path but cannot see a file clicked in the picker, so check the attached filename.
