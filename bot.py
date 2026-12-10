#!/usr/bin/env python3
"""
India Quiz Bot — free bilingual (English + Hindi) daily quiz bot for
SSC (CGL/GD) and Railway (RRB NTPC) exam aspirants.

Modes:
  * WEBHOOK mode  — used on Render free. Runs when WEBHOOK_URL is set.
                    A small Tornado server (the same library python-telegram-bot's
                    webhook extra uses) serves:
                        POST /webhook   -> Telegram updates
                        GET  /health    -> health check / keep-alive ping
                        GET  /          -> simple "bot is running" page
  * POLLING mode  — for local testing. Runs when WEBHOOK_URL is empty.

Environment variables (see .env.example):
  BOT_TOKEN    Telegram bot token from @BotFather          (required)
  WEBHOOK_URL  Public base URL of this service on Render   (webhook mode)
  PORT         Port to listen on                           (default 10000)
  ADMIN_ID     Telegram user id allowed to use /broadcast  (optional)
  DATA_DIR     Folder for the SQLite file                  (optional)

Questions live in questions.json next to this file and are loaded at startup,
so the owner can add/edit questions without touching code.
User scores live in a SQLite file. NOTE: on Render free the disk is
ephemeral, so scores reset on redeploy/restart — an accepted MVP limitation
(see README for the later Neon/Supabase upgrade path).
"""

import asyncio
import json
import logging
import os
import random
import sqlite3
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

# --------------------------------------------------------------------------- #
# Config & data loading
# --------------------------------------------------------------------------- #

BASE_DIR = Path(__file__).resolve().parent
QUESTIONS_FILE = BASE_DIR / "questions.json"

DATA_DIR = Path(os.environ.get("DATA_DIR", "") or BASE_DIR)
DB_PATH = DATA_DIR / "quizbot.db"

ADMIN_ID = os.environ.get("ADMIN_ID", "").strip()

MOCK_QUESTIONS = 25
MOCK_TIME_LIMIT_SECONDS = 20 * 60  # 20 minutes for the mock test
DAILY_QUESTIONS = 10
PRACTICE_QUESTIONS = 10

SUBJECTS = ["GK", "Maths", "Reasoning", "English"]

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
logger = logging.getLogger("india-quiz-bot")


def load_questions():
    with open(QUESTIONS_FILE, encoding="utf-8") as f:
        questions = json.load(f)
    logger.info("Loaded %d questions", len(questions))
    return questions


QUESTIONS = load_questions()
QUESTIONS_BY_ID = {q["id"]: q for q in QUESTIONS}

# --------------------------------------------------------------------------- #
# SQLite storage (users, results, wrong-question review list)
# --------------------------------------------------------------------------- #

_db_lock = threading.Lock()


def db_connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _db_lock, db_connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id        INTEGER PRIMARY KEY,
                exam           TEXT DEFAULT 'SSC',
                lang           TEXT DEFAULT 'en',
                streak         INTEGER DEFAULT 0,
                last_quiz_date TEXT,
                total_answered INTEGER DEFAULT 0,
                total_correct  INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS results (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER,
                mode       TEXT,
                subject    TEXT,
                score      INTEGER,
                total      INTEGER,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS wrong_questions (
                user_id     INTEGER,
                question_id TEXT,
                created_at  TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (user_id, question_id)
            );
            """
        )


def get_user(user_id):
    with _db_lock, db_connect() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            conn.execute("INSERT INTO users (user_id) VALUES (?)", (user_id,))
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return dict(row)


def set_pref(user_id, field, value):
    # field is only ever one of our own literals ("exam" / "lang")
    get_user(user_id)
    with _db_lock, db_connect() as conn:
        conn.execute(f"UPDATE users SET {field} = ? WHERE user_id = ?", (value, user_id))


def record_answer(user_id, question_id, is_correct):
    with _db_lock, db_connect() as conn:
        conn.execute(
            "UPDATE users SET total_answered = total_answered + 1, "
            "total_correct = total_correct + ? WHERE user_id = ?",
            (1 if is_correct else 0, user_id),
        )
        if is_correct:
            conn.execute(
                "DELETE FROM wrong_questions WHERE user_id = ? AND question_id = ?",
                (user_id, question_id),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO wrong_questions (user_id, question_id) "
                "VALUES (?, ?)",
                (user_id, question_id),
            )


def record_result(user_id, mode, subject, score, total):
    """Save a finished session and update the daily streak."""
    today = date.today()
    user = get_user(user_id)
    streak = user["streak"]
    last = user["last_quiz_date"]
    if last != str(today):
        yesterday = str(today - timedelta(days=1))
        streak = streak + 1 if last == yesterday else 1
    with _db_lock, db_connect() as conn:
        conn.execute(
            "INSERT INTO results (user_id, mode, subject, score, total) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, mode, subject, score, total),
        )
        conn.execute(
            "UPDATE users SET streak = ?, last_quiz_date = ? WHERE user_id = ?",
            (streak, str(today), user_id),
        )


def get_results(user_id, limit=5):
    with _db_lock, db_connect() as conn:
        rows = conn.execute(
            "SELECT * FROM results WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_wrong_ids(user_id, limit=10):
    with _db_lock, db_connect() as conn:
        rows = conn.execute(
            "SELECT question_id FROM wrong_questions WHERE user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [r["question_id"] for r in rows]


def all_user_ids():
    with _db_lock, db_connect() as conn:
        rows = conn.execute("SELECT user_id FROM users").fetchall()
        return [r["user_id"] for r in rows]


# --------------------------------------------------------------------------- #
# Text helpers (bilingual)
# --------------------------------------------------------------------------- #

def t(lang, en, hi):
    return hi if lang == "hi" else en


def q_text(q, lang):
    return q["question_hi"] if lang == "hi" else q["question_en"]


def q_options(q, lang):
    return q["options_hi"] if lang == "hi" else q["options_en"]


def q_explanation(q, lang):
    return q["explanation_hi"] if lang == "hi" else q["explanation_en"]


def pool_for(exam, subject=None):
    pool = [
        q
        for q in QUESTIONS
        if q["exam"] in (exam, "both") and (subject is None or q["subject"] == subject)
    ]
    return pool or list(QUESTIONS)


# --------------------------------------------------------------------------- #
# Keyboards
# --------------------------------------------------------------------------- #

def exam_keyboard():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📚 SSC (CGL / GD)", callback_data="exam:SSC")],
            [InlineKeyboardButton("🚂 Railway (RRB NTPC)", callback_data="exam:Railway")],
        ]
    )


def lang_keyboard():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("English", callback_data="lang:en")],
            [InlineKeyboardButton("हिंदी (Hindi)", callback_data="lang:hi")],
        ]
    )


def menu_keyboard(lang):
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "📅 Daily Quiz (10 Qs)", "📅 आज का क्विज़ (10 प्रश्न)"), callback_data="menu:daily")],
            [InlineKeyboardButton(t(lang, "✏️ Topic Practice", "✏️ विषय अभ्यास"), callback_data="menu:practice")],
            [InlineKeyboardButton(t(lang, "⏱️ Mock Test (25 Qs, timed)", "⏱️ मॉक टेस्ट (25 प्रश्न, समयबद्ध)"), callback_data="menu:mock")],
            [InlineKeyboardButton(t(lang, "🏆 My Score", "🏆 मेरा स्कोर"), callback_data="menu:score")],
            [InlineKeyboardButton(t(lang, "📢 Sarkari Naukri Alerts", "📢 सरकारी नौकरी अलर्ट"), callback_data="menu:alerts")],
            [InlineKeyboardButton(t(lang, "⚙️ Change Exam / Language", "⚙️ परीक्षा / भाषा बदलें"), callback_data="menu:settings")],
        ]
    )


def subject_keyboard():
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(f"• {s}", callback_data=f"topic:{s}")] for s in SUBJECTS]
        + [[InlineKeyboardButton("⬅️ Menu", callback_data="menu:home")]]
    )


# --------------------------------------------------------------------------- #
# Quiz session engine (session kept in context.user_data)
# --------------------------------------------------------------------------- #

def start_session(context, mode, questions, subject=None):
    context.user_data["session"] = {
        "mode": mode,
        "subject": subject,
        "questions": [q["id"] for q in questions],
        "idx": 0,
        "correct": 0,
        "start": time.time(),
        "waiting_next": False,
    }


async def send_question(message, context, user):
    session = context.user_data.get("session")
    if not session or session["idx"] >= len(session["questions"]):
        await finish_session(message, context, user)
        return
    q = QUESTIONS_BY_ID[session["questions"][session["idx"]]]
    lang = user["lang"]
    total = len(session["questions"])
    header = f"Q{session['idx'] + 1}/{total} • {q['subject']}"
    if session["mode"] == "mock":
        left = MOCK_TIME_LIMIT_SECONDS - int(time.time() - session["start"])
        header += f" • ⏱️ {max(left, 0) // 60}m {max(left, 0) % 60}s left"
    buttons = [
        [InlineKeyboardButton(opt, callback_data=f"ans:{i}:{q['id']}")]
        for i, opt in enumerate(q_options(q, lang))
    ]
    session["waiting_next"] = False
    await message.reply_text(
        f"{header}\n\n{q_text(q, lang)}",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def finish_session(message, context, user):
    session = context.user_data.pop("session", None)
    if not session:
        return
    lang = user["lang"]
    score, total = session["correct"], len(session["questions"])
    record_result(user["user_id"], session["mode"], session["subject"], score, total)
    fresh = get_user(user["user_id"])
    text = t(
        lang,
        f"✅ Finished! Your score: {score}/{total}\n"
        f"🔥 Streak: {fresh['streak']} day(s)\n"
        f"Use My Score to review your wrong questions.",
        f"✅ समाप्त! आपका स्कोर: {score}/{total}\n"
        f"🔥 स्ट्रीक: {fresh['streak']} दिन\n"
        f"अपने गलत प्रश्न देखने के लिए 'मेरा स्कोर' देखें।",
    )
    await message.reply_text(text, reply_markup=menu_keyboard(lang))


# --------------------------------------------------------------------------- #
# Command handlers
# --------------------------------------------------------------------------- #

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    context.user_data["setup_step"] = "exam"
    await update.message.reply_text(
        t(
            user["lang"],
            "Welcome to India Quiz Bot! 🇮🇳\nFree daily quizzes for SSC & Railway exams.\n\nFirst, choose your exam:",
            "India Quiz Bot में आपका स्वागत है! 🇮🇳\nSSC और रेलवे परीक्षाओं के लिए मुफ़्त दैनिक क्विज़।\n\nसबसे पहले, अपनी परीक्षा चुनें:",
        ),
        reply_markup=exam_keyboard(),
    )


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    await update.message.reply_text(
        t(user["lang"], "Main menu:", "मुख्य मेनू:"),
        reply_markup=menu_keyboard(user["lang"]),
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only: /broadcast <message> sends the message to all known users."""
    sender = update.effective_user.id
    if not ADMIN_ID or str(sender) != ADMIN_ID:
        await update.message.reply_text("⛔ This command is for the admin only.")
        return
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    sent = failed = 0
    for uid in all_user_ids():
        try:
            await context.bot.send_message(uid, f"📢 {text}")
            sent += 1
        except Exception:  # user blocked the bot, etc.
            failed += 1
    await update.message.reply_text(f"Broadcast done. Sent: {sent}, failed: {failed}")


ALERTS_EN = (
    "📢 Sarkari Naukri Alerts\n\n"
    "New vacancy, last-date and admit-card news will be sent here by the admin "
    "as broadcast messages — keep this bot unmuted so you don't miss a date.\n\n"
    "Always verify every notice on the official websites before applying:\n"
    "• SSC: ssc.gov.in\n"
    "• Railways / RRB: indianrailways.gov.in and your regional RRB site\n\n"
    "This bot is for practice only and is not affiliated with SSC or Indian Railways."
)
ALERTS_HI = (
    "📢 सरकारी नौकरी अलर्ट\n\n"
    "नई भर्ती, अंतिम तिथि और प्रवेश पत्र की जानकारी एडमिन द्वारा ब्रॉडकास्ट संदेश "
    "के रूप में यहाँ भेजी जाएगी — कोई तिथि न छूटे, इसके लिए इस बॉट को अनम्यूट रखें।\n\n"
    "आवेदन करने से पहले हर सूचना हमेशा आधिकारिक वेबसाइटों पर जाँचें:\n"
    "• SSC: ssc.gov.in\n"
    "• रेलवे / RRB: indianrailways.gov.in और अपनी क्षेत्रीय RRB साइट\n\n"
    "यह बॉट केवल अभ्यास के लिए है और SSC या भारतीय रेलवे से संबद्ध नहीं है।"
)


# --------------------------------------------------------------------------- #
# Callback (button) handler — one router for all inline buttons
# --------------------------------------------------------------------------- #

async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = get_user(query.from_user.id)
    lang = user["lang"]
    data = query.data or ""
    prefix, _, value = data.partition(":")

    # ---- setup: exam / language choice ----------------------------------- #
    if prefix == "exam":
        set_pref(user["user_id"], "exam", value)
        user = get_user(user["user_id"])
        if context.user_data.get("setup_step") == "exam":
            context.user_data["setup_step"] = "lang"
            await query.message.reply_text(
                t(lang, "Now choose your language:", "अब अपनी भाषा चुनें:"),
                reply_markup=lang_keyboard(),
            )
        else:
            await query.message.reply_text(
                t(lang, f"Exam set to {value}.", f"परीक्षा {value} सेट हो गई।"),
                reply_markup=menu_keyboard(user["lang"]),
            )
        return

    if prefix == "lang":
        set_pref(user["user_id"], "lang", value)
        user = get_user(user["user_id"])
        context.user_data.pop("setup_step", None)
        await query.message.reply_text(
            t(
                user["lang"],
                "All set! Choose an option:",
                "सब तैयार है! एक विकल्प चुनें:",
            ),
            reply_markup=menu_keyboard(user["lang"]),
        )
        return

    # ---- main menu -------------------------------------------------------- #
    if prefix == "menu":
        if value == "home":
            context.user_data.pop("session", None)
            await query.message.reply_text(
                t(lang, "Main menu:", "मुख्य मेनू:"), reply_markup=menu_keyboard(lang)
            )
        elif value == "daily":
            seed = f"{date.today()}:{user['user_id']}"
            qs = random.Random(seed).sample(
                pool_for(user["exam"]), k=min(DAILY_QUESTIONS, len(pool_for(user["exam"])))
            )
            start_session(context, "daily", qs)
            await send_question(query.message, context, user)
        elif value == "practice":
            await query.message.reply_text(
                t(lang, "Choose a topic:", "एक विषय चुनें:"),
                reply_markup=subject_keyboard(),
            )
        elif value == "mock":
            pool = pool_for(user["exam"])
            qs = random.Random().sample(pool, k=min(MOCK_QUESTIONS, len(pool)))
            start_session(context, "mock", qs)
            await query.message.reply_text(
                t(
                    lang,
                    f"⏱️ Mock Test started: {len(qs)} questions, "
                    f"{MOCK_TIME_LIMIT_SECONDS // 60} minutes. No explanations until the end. Good luck!",
                    f"⏱️ मॉक टेस्ट शुरू: {len(qs)} प्रश्न, "
                    f"{MOCK_TIME_LIMIT_SECONDS // 60} मिनट। अंत तक कोई व्याख्या नहीं। शुभकामनाएँ!",
                )
            )
            await send_question(query.message, context, user)
        elif value == "score":
            await show_score(query.message, user)
        elif value == "alerts":
            await query.message.reply_text(
                ALERTS_HI if lang == "hi" else ALERTS_EN,
                reply_markup=menu_keyboard(lang),
            )
        elif value == "settings":
            context.user_data["setup_step"] = "exam"
            await query.message.reply_text(
                t(lang, "Choose your exam:", "अपनी परीक्षा चुनें:"),
                reply_markup=exam_keyboard(),
            )
        return

    if prefix == "topic":
        pool = pool_for(user["exam"], subject=value)
        qs = random.Random().sample(pool, k=min(PRACTICE_QUESTIONS, len(pool)))
        start_session(context, "practice", qs, subject=value)
        await send_question(query.message, context, user)
        return

    # ---- answering -------------------------------------------------------- #
    if prefix == "ans":
        session = context.user_data.get("session")
        if not session or session["waiting_next"]:
            return
        chosen_str, _, qid = value.partition(":")
        if session["idx"] >= len(session["questions"]) or session["questions"][session["idx"]] != qid:
            return  # stale button from an old question
        q = QUESTIONS_BY_ID[qid]
        chosen = int(chosen_str)
        is_correct = chosen == q["correct"]
        if is_correct:
            session["correct"] += 1
        record_answer(user["user_id"], qid, is_correct)

        if session["mode"] == "mock":
            if time.time() - session["start"] > MOCK_TIME_LIMIT_SECONDS:
                await query.message.reply_text(
                    t(lang, "⏰ Time is up!", "⏰ समय समाप्त!")
                )
                await finish_session(query.message, context, user)
                return
            session["idx"] += 1
            await send_question(query.message, context, user)
            return

        # daily / practice: show feedback + explanation, then Next button
        session["waiting_next"] = True
        correct_opt = q_options(q, lang)[q["correct"]]
        feedback = (
            ("✅ " + t(lang, "Correct!", "सही!"))
            if is_correct
            else ("❌ " + t(lang, f"Wrong. Correct answer: {correct_opt}",
                              f"गलत। सही उत्तर: {correct_opt}"))
        )
        feedback += f"\n\n💡 {q_explanation(q, lang)}"
        nxt = InlineKeyboardMarkup(
            [[InlineKeyboardButton(t(lang, "Next ➡️", "अगला ➡️"), callback_data="next:go")]]
        )
        await query.message.reply_text(feedback, reply_markup=nxt)
        return

    if prefix == "next":
        session = context.user_data.get("session")
        if not session:
            return
        session["idx"] += 1
        await send_question(query.message, context, get_user(user["user_id"]))
        return

    if prefix == "wrongs":
        await show_wrongs(query.message, user)
        return


async def show_score(message, user):
    lang = user["lang"]
    results = get_results(user["user_id"])
    lines = [
        t(lang, "🏆 Your Score", "🏆 आपका स्कोर"),
        t(
            lang,
            f"Exam: {user['exam']} • Streak: {user['streak']} day(s)\n"
            f"Total answered: {user['total_answered']} • Correct: {user['total_correct']}",
            f"परीक्षा: {user['exam']} • स्ट्रीक: {user['streak']} दिन\n"
            f"कुल उत्तर दिए: {user['total_answered']} • सही: {user['total_correct']}",
        ),
    ]
    if results:
        lines.append(t(lang, "\nRecent sessions:", "\nहाल के सत्र:"))
        for r in results:
            label = r["mode"] + (f" ({r['subject']})" if r["subject"] else "")
            lines.append(f"• {label}: {r['score']}/{r['total']} — {r['created_at'][:10]}")
    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "🔁 Review Wrong Questions", "🔁 गलत प्रश्न दोहराएँ"), callback_data="wrongs:show")],
            [InlineKeyboardButton("⬅️ Menu", callback_data="menu:home")],
        ]
    )
    await message.reply_text("\n".join(lines), reply_markup=kb)


async def show_wrongs(message, user):
    lang = user["lang"]
    ids = get_wrong_ids(user["user_id"])
    if not ids:
        await message.reply_text(
            t(lang, "🎉 No wrong questions saved. Great job!", "🎉 कोई गलत प्रश्न सहेजा नहीं गया। बहुत बढ़िया!"),
            reply_markup=menu_keyboard(lang),
        )
        return
    parts = [t(lang, "🔁 Your wrong questions (correct answers shown):", "🔁 आपके गलत प्रश्न (सही उत्तर सहित):")]
    for qid in ids:
        q = QUESTIONS_BY_ID.get(qid)
        if not q:
            continue
        parts.append(
            f"\n• {q_text(q, lang)}\n"
            f"✅ {q_options(q, lang)[q['correct']]}\n"
            f"💡 {q_explanation(q, lang)}"
        )
    await message.reply_text("\n".join(parts), reply_markup=menu_keyboard(lang))


# --------------------------------------------------------------------------- #
# Application assembly
# --------------------------------------------------------------------------- #

def build_application(token):
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("menu", cmd_menu))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CallbackQueryHandler(on_button))
    return app


def main():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN environment variable is not set.")
    init_db()
    webhook_url = os.environ.get("WEBHOOK_URL", "").strip()
    port = int(os.environ.get("PORT", "10000"))

    if not webhook_url:
        # Local testing: long polling, no public URL needed.
        logger.info("WEBHOOK_URL not set — starting in POLLING mode (local test).")
        build_application(token).run_polling(drop_pending_updates=True)
        return

    # Production on Render free: webhook mode with a tiny Tornado server that
    # also serves /health (Render health check + GitHub Actions keep-alive).
    logger.info("Starting in WEBHOOK mode on port %d for %s", port, webhook_url)
    asyncio.run(serve_webhook(token, webhook_url, port))


async def serve_webhook(token, webhook_url, port):
    import tornado.web  # part of python-telegram-bot[webhooks]

    app = build_application(token)
    await app.initialize()
    await app.bot.set_webhook(
        url=webhook_url.rstrip("/") + "/webhook", drop_pending_updates=True
    )
    await app.start()

    class HealthHandler(tornado.web.RequestHandler):
        def get(self):
            self.write({"status": "ok"})

    class RootHandler(tornado.web.RequestHandler):
        def get(self):
            self.write("India Quiz Bot is running.")

    class WebhookHandler(tornado.web.RequestHandler):
        async def post(self):
            try:
                data = tornado.escape.json_decode(self.request.body)
                update = Update.de_json(data, app.bot)
                await app.process_update(update)
            except Exception:
                logger.exception("Failed to process update")
            self.set_status(200)
            self.finish()

    server = tornado.web.Application(
        [
            (r"/health", HealthHandler),
            (r"/", RootHandler),
            (r"/webhook", WebhookHandler),
        ]
    )
    server.listen(port)
    logger.info("Webhook server listening on port %d", port)
    try:
        await asyncio.Event().wait()  # run until the platform stops us
    finally:
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    main()
