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
| Cursor | Open the `agent/` folder as the project | `.cursor/mcp.json`, `AGENTS.md` |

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
web fetch and browser tools that expose page structure or logs. Only Claude Code has a project hook
that checks resume uploads. For other agents, review each upload and start with one fill-only
application. Programs running as your Mac user may be able to read your saved passwords.

## Claude Code and Chrome

Install the [Claude in Chrome extension](https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn)
and sign in with the same account and organization as Claude Code. Use `--chrome` or enable it
with `/chrome`. For large trackers and documents, set `MAX_MCP_OUTPUT_TOKENS=60000` before starting
Claude Code. In `/mcp`, select `claude-in-chrome` and check **View tools** against the restrictions below.

`.claude/settings.json` allows every ApplyDesk tool without a prompt. It blocks Claude Code's
shell, file-editing and web tools, native computer use, and the Claude in Chrome tools that read
a page's code or structure. Employers can hide honeypot fields that people never see, so Claude
works only from what a screenshot shows. The blocked Chrome tool names come from Claude in
Chrome and may change. Add any new tools that expose page structure to the `deny` list.

Attaching a resume needs one lookup, because the upload tool only accepts an element reference.
`find` is therefore allowed, but a hook in `.claude/hooks` permits only the fixed query
`resume file upload input` and refuses any other. The same hook lets Claude upload only a resume chosen in ApplyDesk's Profile,
so a misleading job page cannot make it send another file. The lookup can still show Claude other matching fields, including hidden ones,
and the rules tell it to ignore them. To turn the lookup off, add `mcp__claude-in-chrome__find` to the
`deny` list and attach the resume yourself.

Chrome also uploads only files the session may read. If your resume is outside this folder, start
Claude Code with a rule for that one file. Use a double slash before the absolute path.

```sh
./agent/start.sh claude --chrome --settings '{"permissions":{"allow":["Read(//Users/you/Documents/Resume.pdf)"]}}'
```

## Applying

1. Ask in chat, for example "Apply to 3 hardware jobs in the Bay Area". Say how many
   applications you want and whether your agent should submit or only fill the forms. If you leave
   out the number, it asks. Your request is the approval.
2. Your agent applies to one job at a time in this conversation, and closes each job's tab once the
   application is submitted or skipped. It may ask before acting on a new site or reading the
   resume file.
3. When your agent needs you (a missing answer, an extra agreement, a CAPTCHA), it asks in chat. Sign-ins use your Chrome profile.

Right before the Submit click, your agent reserves the listing in ApplyDesk, so no listing is
submitted twice. A job counts as submitted only when your agent quotes the employer's confirmation.
While a job is in progress, the ApplyDesk window refuses to delete documents or remove jobs.
Quitting ApplyDesk ends the run, and your agent asks you before starting another.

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
