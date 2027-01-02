# Setup and reference

New here? Start with the [quick start](../README.md).

## Installed app

Run `start.sh` from `/Applications/ApplyDesk.app/Contents/Resources/Program/agent`, followed by your agent's command. The safety checks need `python3`, which comes with Apple's Command Line Tools (`xcode-select --install`).

| Agent | Command | First time |
| --- | --- | --- |
| Codex Desktop | `start.sh codex app .` | Turn on the ChatGPT extension in Chrome. Trust `vision_guard.py` in `/hooks`. |
| Codex CLI | `start.sh codex` | Same as Codex Desktop. |
| Claude Code | `start.sh claude --chrome` | Install [Claude in Chrome](https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn) and use the same account. Keep PDFs under 10 MB. |
| Antigravity CLI | `start.sh agy --settings ./antigravity-settings.json` | Check each attached file yourself. |
| Cursor | Open the `agent` folder as the project | Check that `vision_guard.py` is listed under **Customize** → **Hooks**. |

To test the connection, ask: "Which ApplyDesk rule topics are available?"

After an update, quit and reopen ApplyDesk, then restart your agent from the new copy.

**Another MCP client:** add a local stdio server with the full path to `start.sh` as the command and `["--mcp"]` as the arguments. Give the agent [AGENTS.md](AGENTS.md), and turn off its shell, file editing, web fetch and page inspection tools.

## Applications

| Status | What to do |
| --- | --- |
| **In browser** | Review the filled form in Chrome. Mark it **Submitted** once you send it, or **Not started** if you don't. |
| **Needs input** | Answer your agent's question in chat. |
| **Check submission** | Look for the employer's confirmation. Don't click Submit again. |

- Say how many jobs you want, and whether to submit or only fill.
- ApplyDesk allows two applications per company and waits 8 minutes between submissions on the same hiring platform.
- Resumes and transcripts must be PDFs of up to 20 MB and 40 pages.
- A blank SAT, ACT or GRE score means you didn't take the test. Companies you haven't listed under relatives or referrals get a No.
- Expected pay is the top of the posted range, or your saved minimum if none is posted.
- Closing the window leaves ApplyDesk running. **Quit** also ends the current run.

## Gmail

Optional. Once connected, your agent reads the emails that arrive while it works on a job, up to 10 minutes back, to find sign-in codes and links. This includes unrelated mail, and the text reaches its AI provider. Access is read-only.

1. In [Google Cloud](https://console.cloud.google.com/), create a project, enable the Gmail API and add yourself as a test user on the OAuth consent screen.
2. Create an OAuth client of type **Desktop app** and download its JSON right away. Later downloads leave out the secret.
3. In **Profile**, click **Connect**, choose that file and sign in.

Google ends test sign-ins after seven days; click **Reconnect** when asked. Open password reset links yourself, and keep codes out of chat.

## Your data

Everything is in `~/Library/Application Support/ApplyDesk`. Employer passwords are encrypted, but the key sits beside them, so other programs running as you could read them. Keep `passwords.json` and `passwords.key` together and private.

## Run from source

You need Python 3.11 or later, Chrome, Apple's Command Line Tools and Poppler.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
mkdir -p build
xcrun clang -fobjc-arc -mmacosx-version-min=14.0 -framework Cocoa -framework ApplicationServices native/launcher.m -o build/ApplyDesk
python run.py
```

Then start your agent with `./agent/start.sh` and a command from the table above.

To try things out without touching your real data, set `APPLYDESK_DATA_DIR` for the agent and pass the same folder to `python run.py --data-dir`.

Run the tests with Node.js installed:

```sh
python -m unittest discover -s tests
npm test
```
