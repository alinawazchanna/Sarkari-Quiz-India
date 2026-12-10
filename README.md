# India Quiz Bot 🇮🇳

A **free** Telegram quiz bot for Indian **SSC (CGL/GD)** and **Railway (RRB NTPC)** exam aspirants.

- Bilingual: every question and menu in **English + Hindi (हिंदी)**
- **Daily Quiz** — 10 questions, a new set every day
- **Topic Practice** — GK, Maths, Reasoning, English (with explanations)
- **Mock Test** — 25 questions, timed (20 minutes)
- **My Score** — score history, daily streak, and a review list of your wrong questions
- **Sarkari Naukri Alerts** — info section; the admin can send alert broadcasts to all users
- Completely free — no premium, no payments

Questions are stored in `questions.json` — you can add or edit questions in that
file without touching any code. The starter file has 40 original questions
(10 per subject), written for the standard SSC/RRB syllabus.

---

## Setup — step by step

### 1. Create the bot on Telegram (BotFather)

1. Open Telegram and search for **@BotFather**.
2. Send `/newbot`, choose a name (e.g. *Sarkari Quiz India*) and a username
   ending in `bot` (e.g. `@SarkariQuizIndiaBot`).
3. BotFather will give you a **token** — keep it secret, you will need it in step 3.
4. Also find your own Telegram user id (search for **@userinfobot** and send
   `/start`) — you will need it for `ADMIN_ID`.

### 2. Put this code on GitHub

1. Create a free account at github.com if you don't have one.
2. Create a **new repository** (private is fine) — e.g. `india-quiz-bot`.
3. Upload/push all files from this folder to the repository, including the
   `.github` folder (it contains the keep-alive workflow).
4. Never upload a real `.env` file or your token — `.gitignore` already blocks it.

### 3. Deploy on Render (free)

1. Create a free account at render.com and click **New + → Blueprint**
   (or *New Web Service* and connect your GitHub repo — Render will read
   `render.yaml` automatically).
2. Connect the GitHub repository from step 2 and create the service.
   - Build command: `pip install -r requirements.txt`
   - Start command: `python bot.py`
   - Plan: **Free**
3. In the service's **Environment** tab, set these variables:
   - `BOT_TOKEN` — the token from BotFather (step 1)
   - `WEBHOOK_URL` — your service's public URL, e.g. `https://india-quiz-bot.onrender.com`
     (you can see it at the top of the Render service page; set it after the
     first deploy, then click **Manual Deploy → Deploy latest commit** once so
     the bot restarts with the URL and registers its webhook)
   - `ADMIN_ID` — your Telegram user id (step 1). Only this user can use `/broadcast`.
4. Open `https://<your-service>.onrender.com/health` in a browser — you should
   see `{"status": "ok"}`.
5. Open your bot in Telegram and send `/start`. Done!

### 4. Keep it awake 24/7 (GitHub keep-alive)

Render free services sleep after about 15 minutes without visitors. This repo
includes a GitHub Actions workflow that pings the bot every 14 minutes:

1. In your GitHub repository, go to **Settings → Secrets and variables →
   Actions → Variables** tab.
2. Add a variable named **`RENDER_URL`** with your Render service URL,
   e.g. `https://india-quiz-bot.onrender.com` (no trailing slash).
3. That's it — the workflow in `.github/workflows/keep-alive.yml` runs
   automatically. You can check it under the repo's **Actions** tab.

> Note: GitHub may pause scheduled workflows on repos with no activity for
> 60 days — pushing any small change (even a new question) re-enables them.
> You can also set up a free UptimeRobot monitor on the same `/health` URL
> as a backup.

---

## Using the bot

| Action | How |
|---|---|
| Start / choose exam & language | `/start` |
| Main menu | `/menu` or the buttons |
| Daily quiz | Menu → **Daily Quiz** (same 10 questions all day, per user) |
| Practice a topic | Menu → **Topic Practice** → pick a subject |
| Mock test | Menu → **Mock Test** (25 questions, 20 minutes, answers at the end) |
| See scores & wrong questions | Menu → **My Score** → **Review Wrong Questions** |
| Send a Naukri alert to all users (admin only) | `/broadcast SSC GD ki nayi bharti aa gayi hai — details: ...` |

## Adding questions

Open `questions.json` and copy any existing question block. Fields:

- `id` — unique short id (e.g. `gk11`)
- `subject` — `GK`, `Maths`, `Reasoning` or `English`
- `exam` — `SSC`, `Railway` or `both`
- `question_en` / `question_hi` — the question in English and Hindi
- `options_en` / `options_hi` — exactly 4 options each
- `correct` — index of the correct option, counting from **0** (0–3)
- `explanation_en` / `explanation_hi` — short explanation shown after answering

Push the change to GitHub and Render will redeploy automatically.
Please write original questions — do not copy from books or coaching PDFs.

## Running locally (testing)

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in BOT_TOKEN only, leave WEBHOOK_URL empty
python bot.py          # empty WEBHOOK_URL = polling mode for local testing
```

(For local runs, load the `.env` values into your shell first, e.g.
`export $(grep -v '^#' .env | xargs)` on Linux/Mac.)

## Known limitation — scores can reset on Render free

Render's free plan has an **ephemeral disk**: the SQLite file (`quizbot.db`)
that stores user scores is lost whenever the service redeploys or restarts,
so streaks and score history may reset. This is acceptable for the free MVP.
Questions are **not** affected (they live in `questions.json` in the repo).

**Later upgrade path:** move user data to a free hosted database such as
**Neon** or **Supabase** (Postgres), or set `DATA_DIR` to a persistent disk
on a paid plan.

## Files in this repo

| File | Purpose |
|---|---|
| `bot.py` | The whole bot (quiz engine, scores, broadcast, webhook + health server) |
| `questions.json` | All quiz questions — edit this to add more |
| `requirements.txt` | Python dependencies (`python-telegram-bot[webhooks]`) |
| `render.yaml` | One-click Render free deployment config |
| `.github/workflows/keep-alive.yml` | Pings `/health` every 14 minutes so Render doesn't sleep |
| `.env.example` | Template of environment variables |
