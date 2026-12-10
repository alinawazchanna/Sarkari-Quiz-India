#!/usr/bin/env python3
"""
GitHub-Only mode: post today's quiz to a Telegram CHANNEL.

Runs as a one-shot script (designed for GitHub Actions on a schedule).
No server, no pip installs — Python standard library only.

What it does:
  1. Sends one intro message to the channel.
  2. Posts 5 quiz polls (Telegram's native quiz type) picked from
     questions.json. The pick is deterministic from the date, so no
     state file is needed and every day gets the next 5 questions
     in rotation.

Environment variables (set as GitHub Secrets):
  BOT_TOKEN   — token from @BotFather
  CHANNEL_ID  — e.g. @YourChannelUsername (public channel) or a
                numeric chat id (private channel)

Usage:
  python post_daily_quiz.py            # real run (needs env vars)
  python post_daily_quiz.py --dry-run  # print only, no API calls,
                                       # no env vars needed
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

QUESTIONS_PER_DAY = 5

# Telegram limits
POLL_QUESTION_LIMIT = 300   # characters for a poll question
POLL_OPTION_LIMIT = 100     # characters for one poll option
EXPLANATION_LIMIT = 200     # characters for a quiz explanation

# India time — the GitHub runner clock is UTC, so compute the
# Indian date explicitly, otherwise early-morning posts would
# carry yesterday's date.
IST = timezone(timedelta(hours=5, minutes=30))

API_BASE = "https://api.telegram.org/bot{token}/{method}"


def truncate(text, limit):
    """Truncate safely to `limit` chars, ending with … if cut."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def load_questions():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "questions.json")
    if not os.path.exists(path):
        path = os.path.join(os.getcwd(), "questions.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    questions = data if isinstance(data, list) else data.get("questions", [])
    if not questions:
        raise ValueError("questions.json contains no questions")
    return questions


def pick_todays_questions(questions, today):
    """Deterministic daily rotation: each day advances by
    QUESTIONS_PER_DAY, wrapping around the full bank. Same date
    always gives the same 5 questions — no state file needed."""
    n = len(questions)
    start = (today.toordinal() * QUESTIONS_PER_DAY) % n
    return [questions[(start + i) % n] for i in range(QUESTIONS_PER_DAY)]


def build_poll_payload(channel_id, q):
    question_text = f"{q['question_en']} / {q['question_hi']}"
    return {
        "chat_id": channel_id,
        "question": truncate(question_text, POLL_QUESTION_LIMIT),
        "options": [truncate(opt, POLL_OPTION_LIMIT) for opt in q["options_en"]],
        "type": "quiz",
        "correct_option_id": int(q["correct"]),
        "explanation": truncate(q.get("explanation_en", ""), EXPLANATION_LIMIT),
        "is_anonymous": False,
    }


def api_call(token, method, payload):
    url = API_BASE.format(token=token, method=method)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API {method} failed: HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Telegram API {method} failed: {e.reason}")
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API {method} failed: {result}")
    return result


def check_poll(payload, q):
    """Structure checks used in --dry-run mode."""
    problems = []
    if len(payload["options"]) != 4:
        problems.append(f"options count is {len(payload['options'])}, expected 4")
    if not (0 <= payload["correct_option_id"] < len(payload["options"])):
        problems.append("correct_option_id out of range")
    if len(payload["question"]) > POLL_QUESTION_LIMIT:
        problems.append("poll question over 300 chars")
    if len(payload["explanation"]) > EXPLANATION_LIMIT:
        problems.append("explanation over 200 chars")
    if any(len(o) > POLL_OPTION_LIMIT for o in payload["options"]):
        problems.append("an option is over 100 chars")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Post today's quiz to a Telegram channel")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be sent, without calling the Telegram API",
    )
    args = parser.parse_args()

    today = datetime.now(IST).date()
    date_str = today.strftime("%d %B %Y")
    intro_text = (
        f"📚 Aaj Ka Quiz — {date_str} | SSC & Railway Daily Practice\n"
        f"📚 आज का क्विज़ — {date_str} | SSC और Railway दैनिक अभ्यास\n"
        f"Har sawal ka jawab poll mein dein — sahi jawab turant dikhega! ✅"
    )

    try:
        questions = load_questions()
    except Exception as e:
        print(f"ERROR: could not load questions.json: {e}", file=sys.stderr)
        return 1

    todays = pick_todays_questions(questions, today)
    channel_placeholder = os.environ.get("CHANNEL_ID", "@YourChannel")
    payloads = [build_poll_payload(channel_placeholder, q) for q in todays]

    if args.dry_run:
        print("=== DRY RUN — nothing will be sent ===\n")
        print(f"[1] INTRO MESSAGE (sendMessage to {channel_placeholder}):")
        print(intro_text)
        print()
        all_ok = True
        for i, (q, payload) in enumerate(zip(todays, payloads), start=1):
            problems = check_poll(payload, q)
            status = "OK" if not problems else "PROBLEM: " + "; ".join(problems)
            if problems:
                all_ok = False
            print(f"[{i + 1}] QUIZ POLL ({q.get('id', '?')}, {q.get('subject', '?')}) — {status}")
            print(f"    question ({len(payload['question'])} chars): {payload['question']}")
            for j, opt in enumerate(payload["options"]):
                mark = " <-- correct" if j == payload["correct_option_id"] else ""
                print(f"      {j}: {opt}{mark}")
            print(f"    explanation ({len(payload['explanation'])} chars): {payload['explanation']}")
            print()
        print(f"Total: 1 intro message + {len(payloads)} quiz polls")
        print("Structure check:", "PASSED" if all_ok else "FAILED")
        return 0 if all_ok else 1

    token = os.environ.get("BOT_TOKEN", "").strip()
    channel_id = os.environ.get("CHANNEL_ID", "").strip()
    missing = [name for name, val in (("BOT_TOKEN", token), ("CHANNEL_ID", channel_id)) if not val]
    if missing:
        print(
            "ERROR: missing environment variable(s): " + ", ".join(missing) + ".\n"
            "Set them as GitHub Secrets (repo Settings → Secrets and variables → Actions), "
            "or run with --dry-run to test without them.",
            file=sys.stderr,
        )
        return 1

    try:
        api_call(token, "sendMessage", {"chat_id": channel_id, "text": intro_text})
        print(f"Intro message sent to {channel_id} for {date_str}")
        for i, payload in enumerate(payloads, start=1):
            payload["chat_id"] = channel_id
            api_call(token, "sendPoll", payload)
            print(f"Poll {i}/{len(payloads)} sent")
            if i < len(payloads):
                time.sleep(1)  # be gentle with the API
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    print("Done — today's quiz posted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
