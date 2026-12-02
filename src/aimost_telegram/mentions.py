"""Opt-in personal mention forwarding at the edge, independent of agent roles."""
from contextlib import contextmanager
import hashlib
import hmac
from pathlib import Path
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse

from aimost.commands import Command

from .transport import TelegramError, request

ROUTE = "/telegram/mention"
ID = re.compile(r"[a-z0-9]{26}")
TOKEN = re.compile(r"[0-9]+:[A-Za-z0-9_-]+")
BOT_NAME = re.compile(r"[A-Za-z0-9_]{5,32}")
CODE = re.compile(r"[A-Za-z0-9_-]{32}")
LINK_TTL = 300
EVENT_TTL = 86400
# Telegram may restart update IDs after one week without a new update.
OFFSET_TTL = 6 * 86400


def check(edge):
    """Half-configured mentions must stop the edge at startup, not answer 404 quietly (an unset set is off)."""
    intended = any(edge.env.get(k, "").strip() for k in
                   ("EDGE_TELEGRAM_MENTIONS_TOKEN", "EDGE_TELEGRAM_MENTIONS_BOT", "EDGE_TELEGRAM_MENTIONS_SITE"))
    if intended and not settings(edge):
        return ("telegram mentions: half-configured — TOKEN, BOT, SITE (https) and SECRET (at least 32 characters) "
                "must all be set in the edge environment")
    return None


def register(reg):
    reg.edge_route(ROUTE, incoming)
    reg.edge_worker(work)
    reg.startup(check)
    for sub, handler, help_text in (
        ("connect", connect, "Link your private Telegram chat."),
        ("status", status, "Show your Telegram subscription."),
        ("disconnect", disconnect, "Stop your Telegram notifications."),
    ):
        reg.command(Command("telegram", sub, "edge", help_text, who=("owner", "person"), handler=handler))


def settings(edge):
    env = edge.env
    token = env.get("EDGE_TELEGRAM_MENTIONS_TOKEN", "").strip()
    bot = env.get("EDGE_TELEGRAM_MENTIONS_BOT", "").strip().lstrip("@")
    secret = env.get("EDGE_TELEGRAM_MENTIONS_SECRET", "")
    site = env.get("EDGE_TELEGRAM_MENTIONS_SITE", "").rstrip("/")
    url = urllib.parse.urlsplit(site)
    if TOKEN.fullmatch(token) and BOT_NAME.fullmatch(bot) and len(secret) >= 32 and (
        url.scheme == "https" and url.hostname and not (url.username or url.query or url.fragment)
    ):
        return token, bot, secret, site
    return None


@contextmanager
def database(edge):
    path = edge.keys_file.parent / "telegram-mentions.sqlite3"
    path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS subscriber (
            user TEXT PRIMARY KEY, chat INTEGER, code TEXT UNIQUE, expires INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS outbox (
            user TEXT, post TEXT, channel TEXT, created INTEGER NOT NULL,
            due INTEGER NOT NULL, attempts INTEGER DEFAULT 0, done INTEGER DEFAULT 0,
            PRIMARY KEY (user, post))""")
        db.execute("""CREATE TABLE IF NOT EXISTS telegram_poll_cursor (
            id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL, received_at INTEGER NOT NULL)""")
        with db:
            yield db
    finally:
        db.close()


def connect(call):
    config = settings(call.edge)
    if not config:
        return "Telegram mention notifications are disabled."
    if not getattr(call.edge, "_telegram_mentions_ready", False):
        return "Telegram is not ready. Try again later."
    code = secrets.token_urlsafe(24)
    digest = hashlib.sha256(code.encode()).hexdigest()
    with database(call.edge) as db:
        db.execute("""INSERT INTO subscriber (user, code, expires) VALUES (?, ?, ?)
            ON CONFLICT(user) DO UPDATE SET code=excluded.code, expires=excluded.expires""",
                   (call.user_id, digest, int(time.time()) + LINK_TTL))
    return f"[Connect Telegram](https://t.me/{config[1]}?start={code}). This one-time link expires in five minutes."


def status(call):
    if not settings(call.edge):
        return "Telegram mention notifications are disabled."
    with database(call.edge) as db:
        linked = db.execute("SELECT 1 FROM subscriber WHERE user=? AND chat IS NOT NULL", (call.user_id,)).fetchone()
    return "Telegram is connected." if linked else "Telegram is not connected."


def disconnect(call):
    if not settings(call.edge):
        return "Telegram mention notifications are disabled."
    with database(call.edge) as db:
        db.execute("DELETE FROM subscriber WHERE user=?", (call.user_id,))
        db.execute("UPDATE outbox SET done=1 WHERE user=?", (call.user_id,))
    return "Telegram is disconnected."


def incoming(edge, body):
    config = settings(edge)
    if not config:
        return 404, {}
    fields = [body.get(key) for key in ("user", "channel", "post")]
    timestamp, signature = body.get("ts"), body.get("signature")
    now = int(time.time())
    if not all(isinstance(value, str) and ID.fullmatch(value) for value in fields) or (
        type(timestamp) is not int or abs(now - timestamp) > LINK_TTL
    ):
        return 400, {}
    expected = hmac.new(config[2].encode(), "\n".join([*fields, str(timestamp)]).encode(), hashlib.sha256).hexdigest()
    if not isinstance(signature, str) or not re.fullmatch(r"[a-f0-9]{64}", signature) or not hmac.compare_digest(signature, expected):
        return 403, {}
    user, channel, post = fields
    with database(edge) as db:
        db.execute("""INSERT OR IGNORE INTO outbox (user, post, channel, created, due)
            SELECT user, ?, ?, ?, ? FROM subscriber WHERE user=? AND chat IS NOT NULL""",
                   (post, channel, timestamp, now, user))
    return 202, {}


def pair(edge, code, chat, now):
    if not isinstance(code, str) or not CODE.fullmatch(code) or type(chat) is not int or chat <= 0:
        return False
    digest = hashlib.sha256(code.encode()).hexdigest()
    with database(edge) as db:
        return db.execute("""UPDATE subscriber SET chat=?, code=NULL, expires=NULL
            WHERE code=? AND expires>?""", (chat, digest, now)).rowcount == 1


def poll(edge, token):
    with database(edge) as db:
        cursor = db.execute("SELECT value, received_at FROM telegram_poll_cursor WHERE id=1").fetchone()
    offset = cursor[0] if cursor and time.time() - cursor[1] < OFFSET_TTL else 0
    updates = request(token, "getUpdates", {"offset": offset, "timeout": 1, "allowed_updates": ["message"]})
    for update in updates:
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        words = (msg.get("text") or "").split()
        if chat.get("type") == "private" and len(words) == 2 and words[0] == "/start":
            if pair(edge, words[1], chat.get("id"), int(time.time())):
                send_pair_result(edge, token, chat["id"], "Telegram is connected to Mattermost.")
        with database(edge) as db:
            db.execute("INSERT OR REPLACE INTO telegram_poll_cursor VALUES (1, ?, ?)",
                       (update["update_id"] + 1, int(time.time())))


def send_pair_result(edge, token, chat, text):
    try:
        request(token, "sendMessage", {"chat_id": chat, "text": text})
    except TelegramError:
        edge.log("telegram mentions: could not acknowledge pairing")


def send_one(edge, token, site, user, post, channel, chat):
    try:
        profile = edge.api("GET", f"/users/{user}")
        member = edge.api("GET", f"/channels/{channel}/members/{user}")
        message = edge.api("GET", f"/posts/{post}")
    except urllib.error.HTTPError as error:
        if error.code in (403, 404):
            return
        raise
    if profile.get("delete_at") or profile.get("is_bot") or member.get("user_id") != user or (
        message.get("channel_id") != channel or message.get("delete_at")
    ):
        return
    with database(edge) as db:
        linked = db.execute("SELECT chat FROM subscriber WHERE user=?", (user,)).fetchone()
    if linked != (chat,):
        return
    request(token, "sendMessage", {
        "chat_id": chat,
        "text": "You were mentioned in Mattermost.",
        "reply_markup": {"inline_keyboard": [[{"text": "Open message", "url": f"{site}/_redirect/pl/{post}"}]]},
    })


def drain(edge, token, site, now):
    with database(edge) as db:
        db.execute("DELETE FROM outbox WHERE created<=?", (now - EVENT_TTL,))
        db.execute("DELETE FROM subscriber WHERE chat IS NULL AND expires<=?", (now,))
        items = db.execute("""SELECT o.user, o.post, o.channel, o.attempts, s.chat
            FROM outbox o JOIN subscriber s ON s.user=o.user
            WHERE o.done=0 AND o.due<=? AND s.chat IS NOT NULL ORDER BY o.due LIMIT 20""", (now,)).fetchall()
    for user, post, channel, attempts, chat in items:
        delay = 0
        blocked = False
        try:
            send_one(edge, token, site, user, post, channel, chat)
        except TelegramError as error:
            blocked = error.status == 403
            if error.status in (400, 403, 404):
                edge.log(f"telegram mentions: permanent delivery rejection ({error.status})")
            else:
                delay = max(5 * 2 ** min(attempts, 7), min(error.retry_after, EVENT_TTL))
        except (OSError, sqlite3.Error):
            delay = 5 * 2 ** min(attempts, 7)
        with database(edge) as db:
            if blocked and db.execute("UPDATE subscriber SET chat=NULL WHERE user=? AND chat=?",
                                      (user, chat)).rowcount:
                db.execute("UPDATE outbox SET done=1 WHERE user=?", (user,))
            if delay:
                db.execute("UPDATE outbox SET due=?, attempts=attempts+1 WHERE user=? AND post=? AND done=0",
                           (int(time.time()) + delay, user, post))
            else:
                db.execute("UPDATE outbox SET done=1 WHERE user=? AND post=?", (user, post))


def work(edge):
    config = settings(edge)
    if not config:
        return
    token, bot, _, site = config
    verified = False
    while True:
        try:
            if not verified:
                identity = request(token, "getMe", {})
                verified = identity.get("username", "").lower() == bot.lower()
                if not verified:
                    edge.log("telegram mentions: bot identity does not match")
            if verified:
                poll(edge, token)
                edge._telegram_mentions_ready = True
        except Exception as error:
            edge._telegram_mentions_ready = False
            edge.log(f"telegram mentions polling: {type(error).__name__}")
        if verified:
            try:
                drain(edge, token, site, int(time.time()))
            except Exception as error:
                edge.log(f"telegram mentions delivery: {type(error).__name__}")
        time.sleep(2 if verified else 30)
