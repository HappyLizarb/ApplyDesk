# ApplyDesk

Your AI agent finds jobs and fills out applications in your Chrome. ApplyDesk keeps your profile, resumes and application history on your Mac, and stops a listing from being submitted twice.

[**Download for Mac**](https://github.com/HappyLizarb/ApplyDesk/releases/latest/download/ApplyDesk.dmg) · Apple Silicon · macOS 14 or later · Google Chrome · Not notarized by Apple

## Get started

1. Open the DMG, drag **ApplyDesk** into **Applications** and open it.
2. In **Profile**, fill in your details, add a PDF resume and save.
3. Start your agent from Terminal. This is the command for Codex Desktop; see [other agents](agent/README.md#installed-app).

   ```sh
   /Applications/ApplyDesk.app/Contents/Resources/Program/agent/start.sh codex app .
   ```

4. Ask in chat:

   > Fill out 3 hardware job applications in the Bay Area. Don't submit them.

Follow along in **Applications**. Your agent asks in chat when it needs you, and leaves CAPTCHAs to you.

## Before you apply

- **It answers some questions for you.** It says Yes to travel, relocation, essential duties, background checks and drug screens. It accepts required terms and creates employer accounts when a form needs one. Start with a fill-only run to see how it answers.
- **Your data reaches its AI provider.** That includes your profile, documents, screenshots and the employer sign-ins it uses. If you connect Gmail, your agent also reads the emails that arrive during a job, up to 10 minutes back, and their text reaches its AI provider too.
- **If a job says Check submission,** look for a confirmation from the employer. Don't click Submit again.

[Setup and reference](agent/README.md) · [Gmail](agent/README.md#gmail) · [Run from source](agent/README.md#run-from-source)
