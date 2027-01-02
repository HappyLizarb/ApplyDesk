# Connect an agent to ApplyDesk

Any local MCP client that supports stdio can read the rules and work with your profile, resumes
and tracker. Searching and applying also require a browser tool that can take screenshots,
click by position and type in your signed-in Chrome. ApplyDesk supplies the information and
checks each submission. Your agent operates the browser.

## Installed app

After copying ApplyDesk to Applications, choose one command in Terminal.

```sh
/Applications/ApplyDesk.app/Contents/Resources/Program/agent/start.sh codex
/Applications/ApplyDesk.app/Contents/Resources/Program/agent/start.sh claude --chrome
```

For another local MCP client, register the same absolute path to `start.sh` as the command
and `["--mcp"]` as the arguments. Adjust the path if you installed the app elsewhere.
This uses the bundled Python runtime. Only connect agents you trust with your application data.

## Start from this checkout

Follow [Run from source](../README.md#run-from-source) to install the dependencies and build the
launcher. From the repository root, choose one command.

| Agent | Command | Project settings |
|---|---|---|
| [Codex CLI](https://developers.openai.com/codex/mcp/) | `./agent/start.sh codex` | `.codex/config.toml`, `AGENTS.md` |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `./agent/start.sh claude --chrome` | `.mcp.json`, `.claude/` |
| Antigravity CLI | `./agent/start.sh agy --settings ./antigravity-settings.json` | `.agents/mcp_config.json`, `antigravity-settings.json` |
| Cursor | Open the `agent/` folder as the project. Check that `vision_guard.py` is listed under **Customize** → **Hooks** | `.cursor/mcp.json`, `.cursor/hooks.json`, `AGENTS.md` |

The default workspace is `~/Library/Application Support/ApplyDesk`. Quit an older build first
if it is using that folder. The helper connects to the service already running for the chosen
folder, even if that service has older rules and tools.

For a first test, choose a separate, empty workspace. You can replace `codex` with
`claude --chrome` or another command from the table.

```sh
APPLYDESK_DATA_DIR="$HOME/Library/Application Support/ApplyDesk-test" ./agent/start.sh codex
```

To view that workspace, run `.venv/bin/python run.py --data-dir "$HOME/Library/Application Support/ApplyDesk-test"`
from the repository root in another terminal. A desktop client launched from the Dock may not
inherit terminal variables. Set an absolute `--data-dir` in its MCP settings if you need a specific workspace.

## Check the connection

1. Trust the `agent/` folder if prompted. Check that `applydesk` appears in `/mcp` in Codex or Claude Code.
2. Ask “Use ApplyDesk's `application_rules` tool with topic `workflow` and tell me which topics are available.”
   This checks the connection without starting an application run or requesting profile data.
3. Before asking for a search or application, check that your agent has the Chrome controls described
   above. Without them, you can still ask “Which of my saved jobs match my profile?”

## Connect another MCP client

Register a local server named `applydesk`. For a client that starts outside `agent/`, use absolute
paths to the launcher and workspace. Replace both example paths with your own.

```json
{
  "command": "/path/to/ApplyDesk/agent/start.sh",
  "args": ["--mcp", "--data-dir", "/Users/you/Library/Application Support/ApplyDesk-test"]
}
```

The project configs use `./start.sh --mcp` from `agent/`. The launcher uses `APPLYDESK_PYTHON` if
set, then the checkout's `.venv`, then the installed ApplyDesk virtual environment. It loads this
checkout's code and leaves stdout to MCP. On the first tool call, the helper reads `session.lock`
and forwards the request over authenticated loopback. If the service is closed, the helper starts
it in the background without a window.

Use [AGENTS.md](AGENTS.md) for clients that need explicit instructions. Disable shell, file editing,
web fetch and browser tools that expose page structure or logs. The Codex and Claude Code project
hooks check extension upload paths and file contents, and the Codex hook also checks a path entered
in the native file picker. For other agents, review each upload and start with one fill-only
application. Their browser tool must be able to read `~/Library/Caches/ApplyDesk/uploads`, where
ApplyDesk lays out the files for the job in progress. Programs running as your Mac user may be able
to read your saved passwords.

## Codex Computer Use

Start Codex in the `agent/` folder with `./agent/start.sh codex` from the repository root.
Open [`/hooks`](https://developers.openai.com/codex/hooks/) and review and trust this project's
[`vision_guard.py`](.codex/vision_guard.py) command before applying. Codex skips untrusted hooks.
The guard applies only in this project. Registering the ApplyDesk MCP server elsewhere does
not load it.

Use the ChatGPT Chrome extension in the Chrome profile you want to apply from. Codex opens
a separate tab for each job. It checks a screenshot after each action and uses coordinates
for visible controls. The project guard restricts `cua_repl` to the calls in [AGENTS.md](AGENTS.md).
It blocks page inspection, selectors and page scripts. For an upload, Codex clicks the visible
control by position and handles the tab's file chooser. The guard checks the exact path and
contents against the files ApplyDesk staged for that job.

When the client supports separate tabs and handoff by tab ID, the main agent can have up to
five sub-agents fill forms for different employers. It starts all jobs in the same ApplyDesk
session and gives each worker the answers and file paths needed for just that form. The worker
hands back the same tab for sign-in, verification, questions and final review. The main agent
checks the returned tab ID and the visible employer, job and applicant before continuing.
Passwords, codes, verification links and email text stay with the main agent.

If handoff is unavailable, Codex works alone in one extension tab at a time. If the extension
is unavailable, Codex can choose native Computer Use before starting a job. Only that fallback
needs a blank tab active in signed-in Chrome before connecting, as the initial connection may
return accessibility text. It uses one shared screen and the native file picker. There the guard
refuses to enter the path of any file that ApplyDesk did not stage. It cannot see which file is
clicked in the picker or named relative to the folder shown, so check the attached file yourself on
this route. Codex keeps the same route throughout each application. If it cannot attach a file, it
asks you for help.

## Claude Code and Chrome

Install the [Claude in Chrome extension](https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn)
and sign in with the same account and organization as Claude Code. Use `--chrome` or enable it
with `/chrome`. For large trackers and documents, set `MAX_MCP_OUTPUT_TOKENS=60000` before starting
Claude Code. In `/mcp`, select `claude-in-chrome` and check **View tools** against the restrictions below.

`.claude/settings.json` allows every ApplyDesk tool without a prompt. It blocks Claude Code's
shell, file-editing and web tools, native computer use, the terminal and built-in browser of the
Claude desktop app, and the Claude in Chrome tools that read a page's code or structure or attach
a screenshot. Employers can hide honeypot fields that people never see, so Claude works only from
what a screenshot shows. The blocked tool names come from Claude in Chrome and the desktop app and
may change. Add any new tools that expose page structure or run commands to the `deny` list.

Attaching a file needs one lookup, because the upload tool only accepts an element reference.
`find` is therefore allowed, but a hook in `.claude/hooks` permits only the fixed queries
`resume file upload input`, `transcript file upload input` and `cover letter file upload input`.
The same hook lets Claude upload only a file that ApplyDesk laid out for the job in progress, one
file per call and only while its contents are unchanged, so a misleading job page cannot make it
send another file. Inside a batch of browser calls the hook refuses the lookup, the upload and every
tool that the settings turn off. The lookup can still show Claude other matching fields, including hidden ones,
and the rules tell it to ignore them. To turn the lookup off, add `mcp__claude-in-chrome__find` to the
`deny` list and attach the files yourself.

Chrome also uploads only files the session may read, and the settings keep ApplyDesk's data folder
unreadable. So when a job begins, ApplyDesk lays out copies of the files that job may attach (your
resume, linked transcripts and a cover letter your agent wrote), in a folder of that job's own, under
`~/Library/Caches/ApplyDesk/uploads`, the one place outside this folder that the project settings
let Claude read. It removes them when the job ends. A workspace outside
`~/Library/Application Support` keeps these copies in its own `uploads` folder instead, which the
settings do not cover. Start Claude Code with a rule for that folder, with a double slash before the
absolute path.

```sh
./agent/start.sh claude --chrome --settings '{"permissions":{"allow":["Read(//path/to/workspace/uploads/**)"]}}'
```

Claude in Chrome sends at most 10 MB in one upload, so keep each resume and transcript below that;
ApplyDesk itself accepts files of up to 20 MB.

After updating ApplyDesk, quit it and open it again, and start your agent from the `agent` folder of
that same copy. ApplyDesk and this hook must match: with an older one on either side, every upload
is refused.

## Applying

1. Ask in chat, for example "Apply to 3 hardware jobs in the Bay Area". Say how many
   applications you want and whether your agent should submit or only fill the forms. If you leave
   out the number, it asks. Your request is the approval.
2. Your agent applies in this conversation. When independent Chrome tabs can be handed back for
   review, up to five sub-agents may fill forms at once, each at a different company. Otherwise
   the main agent works one job at a time. Only the main agent checks every finished form and
   submits. It closes each job's tab once the application is submitted or skipped. A job it skips, for example over a requirement you do not
   meet, is removed from your tracker, and it tells you why. It may ask before acting on a new site.
3. When your agent needs you (a missing answer, an extra agreement, a CAPTCHA), it asks in chat.
   It uses a matching Chrome session or saved employer login. If you have no account, it prefers a
   guest application and registers only when required. It asks before requesting a password reset.
   If the browser blocks credential entry, complete that step on the employer's site.

When you change your profile mid-application, the agent calls `refresh_job` and rechecks the
affected fields and attachments in the same draft. It asks if none of the required choices fit.
When scheduling equally preferred jobs, it can use the platform waits in `workspace_overview` to
choose the next job while respecting your requested order.

Right before the Submit click, your agent reserves the listing in ApplyDesk, so no listing is
submitted twice. A job counts as submitted only when your agent quotes the employer's confirmation.
While a job is in progress, the ApplyDesk window refuses to delete documents, replace a resume or
remove jobs. Quitting ApplyDesk ends the run, and your agent asks you before starting another.

Your agent never writes or sends email. It skips an application that can only be completed by
sending one. When a job in progress asks for an emailed code or link, the main agent reads the
emails that arrive while that job is in progress, up to 10 minutes back, through ApplyDesk's
read-only Gmail connection (`recent_mail`). It picks out the code or link itself, so the text of
those emails, unrelated ones included, reaches its AI provider. It never opens Gmail or another
mail site in Chrome. See [Email verification](../README.md#email-verification).

A long application takes many steps. Each one counts toward your agent's usage
limits, and screenshots use more.

## Try it

In ApplyDesk's **Applications** page, **Find jobs** (shown while the tracker is empty) and **Copy apply
request** in a job's details copy a request you can paste here. You can also type your own:

- "Find three entry-level data analyst jobs in Seattle and save them."
- "Read my profile and tell me which saved jobs I don't meet the requirements for."
- "I'm authorized to work in the US without sponsorship. Record that."
- "Apply to the jobs you saved, two at most."
- "Fill out the Example Press application but don't submit it."
