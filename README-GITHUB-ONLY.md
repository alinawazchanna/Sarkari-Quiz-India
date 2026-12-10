# GitHub-Only Mode — Daily Quiz Channel (No Server, 100% Free)

This is the simple version of the project. It runs **only on GitHub** —
no Render, no server, no cost. A GitHub Actions schedule runs
`post_daily_quiz.py` once a day, and the script posts to your
Telegram **channel**:

1. One intro message: "📚 Aaj Ka Quiz — [date] | SSC & Railway Daily Practice"
2. Five quiz polls (Telegram's built-in quiz type — users tap an
   option and instantly see the correct answer and explanation)

Questions come from `questions.json` (English question, Hindi
translation shown with it, English options). Each day the script
automatically picks the next 5 questions in rotation.

## What this mode does NOT do

- ❌ No chatting with the bot (no personal quiz in DM)
- ❌ No personal score, streak, or wrong-question list
- ❌ No mock test

Those features need a bot that is online all the time — that is the
Render version in `README.md`. This GitHub-only mode is only for
posting the daily quiz to a channel. Many channels grow with just
this — you can upgrade later any time, the questions file is the same.

## Setup — 5 steps

### 1. Create a Telegram channel
- Telegram → New Channel. Pick a name with a search keyword,
  e.g. **SSC Quiz India** or **Sarkari Quiz Daily**.
- Make it **Public** and choose a username, e.g. `@SSCQuizIndia`.

### 2. Create the bot and add it to the channel
- Chat with `@BotFather` → `/newbot` → follow the steps → copy the
  **token** it gives you (keep it secret, never share it in chat).
- Open your channel → Administrators → Add Admin → add your bot,
  and give it permission to **Post Messages**.

### 3. Create the GitHub repo
- Create a free account at github.com if you don't have one.
- Create a new repository (e.g. `india-quiz-bot`) and upload
  **all files** of this project, including the `.github` folder.

### 4. Add the two secrets
- In the repo: **Settings → Secrets and variables → Actions →
  New repository secret**
- Add `BOT_TOKEN` — the token from BotFather.
- Add `CHANNEL_ID` — your channel's username with @,
  e.g. `@SSCQuizIndia`. (For a public channel the @username works
  as the ID — that's all you need.)

### 5. Test it now
- Go to the **Actions** tab → **Daily Quiz** → **Run workflow**.
- Within a minute, the intro message and 5 quiz polls should appear
  in your channel.
- After this test, it runs **automatically every day at 8:00 AM
  India time** (you can change the time in
  `.github/workflows/daily-quiz.yml`).

## Good to know
- **Cost: zero.** Scheduled GitHub Actions runs are the intended
  use of this setup — the script runs for a few seconds a day.
- **Adding questions:** just edit `questions.json` and upload the
  updated file. Keep the same format as the existing questions.
- **Test on your computer first (optional):**
  `python post_daily_quiz.py --dry-run` prints exactly what would
  be posted, without needing a token.
- If a run fails, open the red run in the Actions tab — the error
  message will say what is wrong (usually a wrong token or the bot
  is not an admin of the channel).
