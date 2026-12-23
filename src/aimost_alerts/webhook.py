"""``POST /alerts`` — an Alertmanager webhook laid out into the threads of the ``alerts`` channel (alerts spec).

The request carries ``Authorization: Bearer <EDGE_ALERTS_SECRET>`` and the Alertmanager webhook body:
``{"status": "firing"|"resolved", "alerts": [{"status", "labels" {alertname, instance, severity, ntfy_topic},
"annotations" {summary|description}, "startsAt", ...}]}``.

- The topic is ``labels.ntfy_topic``; empty or not a topic of the threads file — ``EDGE_ALERTS_DEFAULT_TOPIC``
  (``db-state``). The thread is ``threads[topic]`` from ``EDGE_ALERTS_FILE``; no thread — the alert is skipped with a
  log line.
- The line is ``alertname · instance · severity — summary`` (``description`` when there is no summary), whitespace
  collapsed, at most 190 characters.
- The post is made by the role's bot (``EDGE_ALERTS_BOT_TOKEN``), never by the edge account: the expiry pass deletes
  the posts of other bots, never the edge account's own. Its props: ``<prefix>_post_kind`` = ``report``,
  ``<prefix>_expires_at`` = now + ``EDGE_ALERTS_TTL_D`` days (3), and ``agent`` = ``EDGE_ALERTS_ROLE`` when set.
- One alert is posted once per ``alertname|instance|startsAt``: Alertmanager repeats firing notifications, so the
  status of each key is kept in ``EDGE_ALERTS_STATE`` (``<edge data dir>/alerts-state.json``; records older than
  ``EDGE_ALERTS_KEEP_D`` days are dropped). A resolved alert is posted once as ``✅ resolved — <line>``.
- A post that fails answers 502 so Alertmanager retries; alerts already posted are in the state and are not posted
  again. A missing threads file or channel is logged and skipped (200); a failed channel lookup (Mattermost did not
  answer) answers 502 too.
- Delivery is at-least-once: a crash between the post and the state write can repeat one line on the retry.
"""

from __future__ import annotations

import hmac
import json
import math
import os
import threading
import time
from typing import Dict, Optional, Tuple

from aimost import mattermost
from aimost.names import P

ROUTE = "/alerts"
LINE_MAX = 190
DAY_MS = 86_400_000
STATUSES = ("firing", "resolved")
_LOCK = threading.Lock()                 # the state file: one webhook at a time


class Bad(Exception):
    """The plugin is on (a secret is set) but its configuration is incomplete — an edge startup error."""


def _env(edge, name: str, default: str = "") -> str:
    v = edge.env.get(name)
    v = "" if v is None else str(v).strip()
    return v or default


def _clean(v) -> str:
    return " ".join(str(v if v is not None else "").split())


def _token(edge) -> str:
    token = _env(edge, "EDGE_ALERTS_BOT_TOKEN")
    if token:
        return token
    path = _env(edge, "EDGE_ALERTS_BOT_TOKEN_FILE")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""
    return ""


def settings(edge) -> Optional[dict]:
    """The settings, or None when the plugin is off (no ``EDGE_ALERTS_SECRET``); raises Bad when half-configured."""
    secret = _env(edge, "EDGE_ALERTS_SECRET")
    if not secret:
        return None
    token, threads = _token(edge), _env(edge, "EDGE_ALERTS_FILE")
    missing = [n for n, v in (("EDGE_ALERTS_BOT_TOKEN (or EDGE_ALERTS_BOT_TOKEN_FILE)", token),
                              ("EDGE_ALERTS_FILE", threads)) if not v]
    if missing:
        raise Bad("alerts: enabled but not configured — set " + ", ".join(missing) + " in the edge environment")
    ttl_raw, keep_raw = _env(edge, "EDGE_ALERTS_TTL_D", "3"), _env(edge, "EDGE_ALERTS_KEEP_D", "30")
    try:
        ttl_d, keep_d = float(ttl_raw), float(keep_raw)
    except ValueError:
        ttl_d = keep_d = 0.0
    if not (math.isfinite(ttl_d) and math.isfinite(keep_d) and ttl_d > 0 and keep_d > 0):
        raise Bad(f"alerts: EDGE_ALERTS_TTL_D / EDGE_ALERTS_KEEP_D are days, numbers above zero — got {ttl_raw!r}, "
                  f"{keep_raw!r}")
    state = _env(edge, "EDGE_ALERTS_STATE") or os.path.join(str(edge.data_dir), "alerts-state.json")
    folder = os.path.dirname(state) or "."
    if not os.path.isdir(folder) or not os.access(folder, os.W_OK) or (
            os.path.exists(state) and not os.access(state, os.W_OK)):
        raise Bad(f"alerts: EDGE_ALERTS_STATE {state!r} is not writable — the state file cannot be kept there")
    return {"secret": secret, "token": token, "file": threads, "role": _env(edge, "EDGE_ALERTS_ROLE"),
            "state": state, "ttl_ms": int(ttl_d * DAY_MS), "keep_ms": int(keep_d * DAY_MS),
            "topic": _env(edge, "EDGE_ALERTS_DEFAULT_TOPIC", "db-state")}


def check(edge) -> Optional[str]:
    """The edge startup check: a half-configured alerts plugin stops the edge instead of answering 404."""
    try:
        settings(edge)
    except Bad as e:
        return str(e)
    return None


def _authorized(header: str, secret: str) -> bool:
    scheme, _, token = (header or "").partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(token.strip().encode("utf-8"), secret.encode("utf-8"))


def _threads(path: str) -> Optional[Tuple[str, Dict[str, str]]]:
    """``(channel, threads)`` from the file; None when it is missing or not of the shape."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    channel, raw = _clean(d.get("channel")), d.get("threads")
    if not channel or not isinstance(raw, dict):
        return None
    threads = {str(k): str(v).strip() for k, v in raw.items()
               if isinstance(k, str) and isinstance(v, str) and v.strip()}
    return channel, threads


def _status(v) -> str:
    s = str(v or "").strip().lower()
    return s if s in STATUSES else ""


def _topic(labels: dict, default: str, roots: Dict[str, str]) -> str:
    t = _clean(labels.get("ntfy_topic"))
    return t if t and t in roots else default


def _line(alert: dict) -> str:
    labels = alert.get("labels") if isinstance(alert.get("labels"), dict) else {}
    ann = alert.get("annotations") if isinstance(alert.get("annotations"), dict) else {}
    head = " · ".join(x for x in (_clean(labels.get("alertname")), _clean(labels.get("instance")),
                                   _clean(labels.get("severity"))) if x)
    summ = _clean(ann.get("summary")) or _clean(ann.get("description"))
    line = head + " — " + summ if head and summ else head or summ
    return line if len(line) <= LINE_MAX else line[:LINE_MAX - 1].rstrip() + "…"


def _api(conn: dict, method: str, path: str, body: object = None) -> object:
    return mattermost.api(conn, method, path, body)


def _channel_id(edge, s: dict, name: str) -> str:
    """The channel ``name`` among the bot's teams; "" when the bot is not in it."""
    conn = {"URL": edge.mm_url, "BOT_TOKEN": s["token"]}
    me = _api(conn, "GET", "/users/me") or {}
    uid = me.get("id") or ""
    for team in _api(conn, "GET", f"/users/{uid}/teams") or []:
        for c in _api(conn, "GET", f"/users/{uid}/teams/{team['id']}/channels") or []:
            if c.get("name") == name and c.get("type") in ("O", "P") and not c.get("delete_at"):
                return c.get("id") or ""
    return ""


def _post(edge, s: dict, cid: str, root: str, text: str) -> None:
    props = {P("post_kind"): "report", P("expires_at"): int(time.time() * 1000) + s["ttl_ms"]}
    if s["role"]:
        props["agent"] = s["role"]
    _api({"URL": edge.mm_url, "BOT_TOKEN": s["token"]}, "POST", "/posts",
         {"channel_id": cid, "root_id": root, "message": text, "props": props})


def _load_state(path: str) -> Dict[str, Tuple[str, int]]:
    """key → (status, when ms); a missing or broken file is empty."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    seen = d.get("seen") if isinstance(d, dict) else None
    out: Dict[str, Tuple[str, int]] = {}
    if isinstance(seen, dict):
        for k, v in seen.items():
            if isinstance(v, dict) and v.get("s") in STATUSES and type(v.get("at")) is int:
                out[str(k)] = (v["s"], v["at"])
    return out


def _save_state(path: str, seen: Dict[str, Tuple[str, int]], now: int, keep_ms: int) -> None:
    kept = {k: {"s": s, "at": at} for k, (s, at) in seen.items() if now - at <= keep_ms}
    tmp = f"{path}.{os.getpid()}.tmp"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"seen": kept}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def incoming(edge, body: dict):
    """The edge route: POST /alerts with the Bearer secret and the Alertmanager webhook body."""
    try:
        s = settings(edge)
    except Bad as e:
        edge.log(str(e))
        return 503, {}
    if not s:
        return 404, {}
    if not _authorized(edge.headers.get("authorization", ""), s["secret"]):
        return 401, {}
    alerts = body.get("alerts")
    if not isinstance(alerts, list):
        return 400, {}
    th = _threads(s["file"])
    if not th:
        edge.log("alerts: threads file is missing or not {channel, threads} — nothing posted")
        return 200, {"posted": 0, "skipped": len(alerts)}
    channel, roots = th
    now = int(time.time() * 1000)
    with _LOCK:
        seen = _load_state(s["state"])
        posted = skipped = failed = 0
        cid: Optional[str] = None
        lookup_failed = False
        for a in alerts:
            if not isinstance(a, dict):
                skipped += 1
                continue
            labels = a.get("labels") if isinstance(a.get("labels"), dict) else {}
            st = _status(a.get("status")) or _status(body.get("status"))
            key = "{}|{}|{}".format(_clean(labels.get("alertname")) or "?", _clean(labels.get("instance")),
                                    str(a.get("startsAt") or ""))
            if not st or seen.get(key, ("", 0))[0] == st:
                skipped += 1
                continue
            topic = _topic(labels, s["topic"], roots)
            root = roots.get(topic, "")
            if not root:
                edge.log(f"alerts: no thread for topic {topic!r} — alert skipped")
                skipped += 1
                continue
            if cid is None:
                try:
                    cid = _channel_id(edge, s, channel) or ""
                except Exception as x:          # Mattermost did not answer: the alert is not lost, the report is
                    edge.log(f"alerts: channel lookup: {type(x).__name__}")
                    cid, lookup_failed = "", True
            if lookup_failed:
                failed += 1
                continue
            if not cid:
                edge.log(f"alerts: no channel {channel!r} the bot is in — alert skipped")
                skipped += 1
                continue
            text = _line(a) if st == "firing" else "✅ resolved — " + _line(a)
            try:
                _post(edge, s, cid, root, text)
            except Exception as x:
                edge.log(f"alerts: post to thread {root}: {type(x).__name__}")
                failed += 1
                continue
            seen[key] = (st, now)
            posted += 1
        if posted:
            try:
                _save_state(s["state"], seen, now, s["keep_ms"])
            except OSError as x:
                edge.log(f"alerts: state not saved: {type(x).__name__}")
                failed += 1
    return (502 if failed else 200), {"posted": posted, "skipped": skipped}
