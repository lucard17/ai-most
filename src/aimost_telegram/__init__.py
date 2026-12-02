"""Built-in optional plugin ``telegram`` (extensions spec): the questions waiting for the owner also reach one
Telegram chat — the owner's pocket, while the chat keeps the whole story unchanged.

Off until listed (``PLUGINS=telegram`` in the connection, or ``AIMOST_PLUGINS``). Needs ``TELEGRAM_TOKEN`` and
``TELEGRAM_CHAT_ID`` in the connection environment. On each bridge pass the channel is offered the open questions
(the rows behind the "Waiting for you" pin) and sends: a blocking item at once, a non-blocking one after
``TELEGRAM_AFTER_H`` (default 0.5 h) since the ask, and a still-open item not sooner than ``TELEGRAM_REPEAT_H``
(default 2 h) after its last send. An answered or cancelled item sends nothing more.

A message is plain text: the item title, the asking role, the post link, 🔴 for blocking. Never a question body,
never a value from the environment; the token never appears in logs or in the send state
(``<state>/<conn>.telegram.json``, keys only — send times). Transport failures raise without the token: the bridge
logs the channel by name and retries on the next pass.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

NAME = "telegram"
VERSION = "0.1.0"
KINDS = ("notify",)


def register(reg) -> None:
    reg.notify_channel(Telegram())


def send(token: str, text: str, chat_id: str) -> None:
    """One plain-text sendMessage; raises RuntimeError without the token on any failure."""
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"telegram send failed (HTTP {e.code})") from None
    except Exception as e:
        raise RuntimeError(f"telegram send failed ({type(e).__name__})") from None


class Telegram:
    def notify(self, conn: dict, rows: list, now: float = None) -> None:
        token, chat = conn.get("TELEGRAM_TOKEN", "").strip(), conn.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat:
            return
        from aimost import paths
        now = time.time() if now is None else now
        after = float(conn.get("TELEGRAM_AFTER_H", "0.5") or "0.5") * 3600
        every = float(conn.get("TELEGRAM_REPEAT_H", "2") or "2") * 3600
        sp = paths.link_state_dir() / f"{conn.get('NAME', 'default')}.telegram.json"
        try:
            st = json.loads(sp.read_text())
        except Exception:
            st = {}
        live = set()
        for r in rows:
            key = r.get("key")
            if not key:
                continue
            live.add(key)
            if not (r.get("blocking") or now - (r.get("at") or 0) / 1000 >= after):
                continue
            if now - st.get(key, 0) < every:
                continue
            text = ("🔴 " if r.get("blocking") else "⏳ ") + f"Waiting: {r.get('who')} · «{(r.get('title') or '')[:100]}»" \
                + (f"\n{r['link']}" if r.get("link") else "")
            send(token, text, chat)
            st[key] = now
            _save(sp, {k: v for k, v in st.items() if k in live})
        _save(sp, {k: v for k, v in st.items() if k in live})


def _save(sp, st: dict) -> None:
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(st))
