"""A woken ``mcode`` turn over the agent-client protocol (delivery spec: "A closed ``mcode`` role is woken over the
agent-client protocol", "A permission request of a woken ``mcode`` turn is asked as a chat card").

``aimost mcode-acp run <role> --unread <n> [--model <m>]`` starts ``mcode acp`` in the role's directory, resumes the
session the adapter's map holds for the role (``session/load`` — never ``session/new``), sets ``permissionMode`` to
``default`` (Ask, ``AIMOST_MCODE_ACP_PERMISSION``) and the entry's model on that process alone, and sends the wake text
as ``session/prompt``. A ``session/request_permission`` of that turn becomes a question card of the role's bot
(``post.Poster.ask``): the owner and the role's confirmers press an option, which answers ``mcode`` with the option's
``optionId``; a decline, a free-text answer or no press within ``AIMOST_MCODE_ACP_PERM_TIMEOUT_S`` (900 s) is
``cancelled``.

State, under ``<state>/adapters/mcode-acp/``: ``<role>.lock`` — held by the running worker (``running`` probes it with
a non-blocking flock; the adapter's ``live`` answers ``busy`` while it is held); ``<role>.json`` — the pid and start of
the worker while it runs; ``<role>.log`` — the worker's log.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from . import connections, dispatch, inbox, oslock, paths, post, questions
from .adapters import mcode as mcode_adapter

DEFAULT_PERMISSION = "default"
DEFAULT_PERM_TIMEOUT_S = 900.0
DEFAULT_POLL_S = 1.0
CONTENT_MAX = 600     # of a write's content in the card's text
INPUT_MAX = 600       # of any other input text in the card's text
INIT_TIMEOUT_S = 120  # initialize and session/load waits; the prompt's result is waited for without a bound
CONFIG_TIMEOUT_S = 30
QID_RE = re.compile(r"question (ask-[0-9a-f]+)")

KIND_MEANING = {
    "allow_once": "allow this one action",
    "allow_always": "allow it now and for the rest of this turn",
    "reject_once": "refuse — mcode skips this action",
    "reject_always": "refuse it and the rest of this kind for the turn",
}
QUESTION_MEANING = "pick this answer for mcode's question"
QUESTION_CANCEL = "no answer — mcode goes on without one"
ACP_FLAGS = ("--append-system-prompt", "--append-system-prompt-file")


# ── state: the lock, the marker, the log ─────────────────────────────────────────────────────────────────────────────────
def worker_dir() -> Path:
    return paths.state_dir() / "adapters" / "mcode-acp"


def lock_path(role: str) -> Path:
    return worker_dir() / f"{role}.lock"


def marker_path(role: str) -> Path:
    return worker_dir() / f"{role}.json"


def log_path(role: str) -> Path:
    return worker_dir() / f"{role}.log"


HOLD_WAIT_S = 0.5     # how long ``_hold`` retries a lock a probe of ``running`` holds for an instant
HOLD_STEP_S = 0.02


def running(name: str) -> bool:
    """True while a worker of ``name`` holds the role's lock: a non-blocking shared flock probe, taken and dropped at
    once — a shared probe does not make another probe see the role as busy. A read: the lock file and its directory
    are not created here (an absent lock answers False; on Windows the byte lock needs a writable descriptor)."""
    p = lock_path(name)
    try:
        lf = open(p, "rb" if os.name != "nt" else "r+b")
    except FileNotFoundError:
        return False
    except OSError:
        return False
    try:
        try:
            oslock.flock(lf, oslock.LOCK_SH | oslock.LOCK_NB)
        except OSError:
            return True
        try:
            oslock.flock(lf, oslock.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        lf.close()


@contextmanager
def _hold(role: str) -> Iterator[bool]:
    """The role's worker lock; yields False when another worker holds it. A probe of ``running`` holds the lock for a
    moment, so a busy lock is tried again for up to ``HOLD_WAIT_S`` before giving up. The write path: it creates the
    state directory and the lock file."""
    paths.private_dir(worker_dir())
    f = lock_path(role)
    with open(f, "a") as lf:
        deadline = time.monotonic() + HOLD_WAIT_S
        while True:
            try:
                oslock.flock(lf, oslock.LOCK_EX | oslock.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(HOLD_STEP_S)
        try:
            yield True
        finally:
            try:
                oslock.flock(lf, oslock.LOCK_UN)
            except OSError:
                pass


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def permission_mode() -> str:
    return (os.environ.get("AIMOST_MCODE_ACP_PERMISSION") or DEFAULT_PERMISSION).strip() or DEFAULT_PERMISSION


def _env_f(key: str, default: float) -> float:
    try:
        v = float(os.environ.get(key) or default)
    except ValueError:
        return default
    return v if v > 0 else default


def perm_timeout() -> float:
    return _env_f("AIMOST_MCODE_ACP_PERM_TIMEOUT_S", DEFAULT_PERM_TIMEOUT_S)


def poll_s() -> float:
    return _env_f("AIMOST_MCODE_ACP_POLL_S", DEFAULT_POLL_S)


def _opt(args: List[str], flag: str) -> str:
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(flag + "="):
            return a[len(flag) + 1:]
    return ""


def acp_args(args: List[str]) -> List[str]:
    """The entry's arguments that ``mcode acp`` takes: ``--no-ptc`` and the append-system-prompt flags with their
    values. ``--cwd`` is the directory the process runs in, ``--model`` is ``session/set_config_option``, and
    ``--permission`` is not a flag of ``acp`` (the ACP run always takes its mode from ``AIMOST_MCODE_ACP_PERMISSION``)."""
    out: List[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--no-ptc":
            out.append(a)
        elif a in ACP_FLAGS and i + 1 < len(args):
            out += [a, args[i + 1]]
            i += 1
        elif any(a.startswith(f + "=") for f in ACP_FLAGS):
            out.append(a)
        i += 1
    return out


# ── the worker ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def run(role: str, unread: int = 0, *, model: str = "") -> int:
    """The worker of one woken ``mcode`` turn: the role's lock, log and marker, the ``mcode acp`` process and its turn.
    Returns 0 when the turn ended (or another worker held the lock — it starts no harness), non-zero when the run
    failed; the reason is the last line of the worker's log."""
    inbox.valid_name(role)
    with _hold(role) as held:
        if not held:
            return 0
        paths.private_dir(worker_dir())
        mp = marker_path(role)
        with open(log_path(role), "w", encoding="utf-8") as lf:
            def log(msg: str) -> None:
                try:
                    lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
                    lf.flush()
                except OSError:
                    pass
            try:
                mp.write_text(json.dumps({"pid": os.getpid(), "at": int(time.time())}), encoding="utf-8")
            except OSError:
                pass
            try:
                return _turn(role, unread, model=model, log=log, err=lf)
            except Exception as e:   # one line into the log; the marker and the lock are released below
                log(f"failed — {type(e).__name__}: {' '.join(str(e).split())[:300]}")
                return 1
            finally:
                try:
                    mp.unlink(missing_ok=True)
                except OSError:
                    pass


class _Ctx:
    def __init__(self, role: str, timeout: float, poll: float, log):
        self.role, self.timeout, self.poll, self.log = role, timeout, poll, log


def _turn(role: str, unread: int, *, model: str, log, err) -> int:
    args = [str(x) for x in mcode_adapter.registry_roles().get(role, [])]
    cwd = mcode_adapter.pinned_dir(args)
    sid = mcode_adapter.find(role)
    if not sid or not cwd:
        log("no session in the adapter's map or no --cwd in the entry — nothing to resume")
        return 2
    cwd = os.path.expanduser(cwd)
    binary = mcode_adapter.mcode_bin()
    if shutil.which(binary) is None:
        log(f"the mcode binary {binary!r} is not on PATH")
        return 2
    mode = permission_mode()
    want_model = model or _opt(args, mcode_adapter.MODEL_FLAG)
    argv = [binary, "acp"] + acp_args(args)
    ctx = _Ctx(role, perm_timeout(), poll_s(), log)
    log(f"mcode acp in {cwd} for {role} ({sid}): permissionMode {mode}" + (f", model {want_model}" if want_model else ""))
    proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    acp = _Acp(proc, lambda msg: handle_request(ctx, acp, msg))
    try:
        r = acp.wait(acp.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}}), timeout=INIT_TIMEOUT_S)
        if "error" in r:
            log(f"initialize failed: {_err(r['error'])}")
            return 2
        r = acp.wait(acp.request("session/load", {"sessionId": sid, "cwd": cwd, "mcpServers": []}), timeout=INIT_TIMEOUT_S)
        if "error" in r:
            log(f"session/load {sid} failed: {_err(r['error'])}")
            return 3
        r = acp.wait(acp.request("session/set_config_option",
                                 {"sessionId": sid, "configId": "permissionMode", "value": mode}), timeout=CONFIG_TIMEOUT_S)
        if "error" in r:
            log(f"permissionMode {mode!r} refused: {_err(r['error'])}")
            return 4
        if want_model:
            r = acp.wait(acp.request("session/set_config_option",
                                     {"sessionId": sid, "configId": "model", "value": want_model}), timeout=CONFIG_TIMEOUT_S)
            if "error" in r:
                log(f"model {want_model!r} refused: {_err(r['error'])}")
                return 4
        r = acp.wait(acp.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text",
                                                                               "text": dispatch.wake_prompt(role, unread)}]}))
        if "error" in r:
            log(f"session/prompt failed: {_err(r['error'])}")
            return 5
        log(f"turn ended ({(r.get('result') or {}).get('stopReason', '')})")
        return 0
    except TimeoutError as e:
        log(f"timed out: {e}")
        return 6
    except _Closed as e:
        log(f"the harness went away: {e}")
        return 7
    finally:
        _stop(proc)


def _stop(proc: subprocess.Popen) -> None:
    try:
        if proc.stdin is not None:
            proc.stdin.close()
    except OSError:
        pass
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    except OSError:
        pass


def _err(error: object) -> str:
    if isinstance(error, dict):
        return f"{error.get('code', '?')}: {error.get('message', '')}"
    return str(error)


# ── the JSON-RPC client over stdio ───────────────────────────────────────────────────────────────────────────────────────
class _Closed(Exception):
    """The harness closed its output (or its stdin is gone)."""


class _RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class _Acp:
    """One ``mcode acp`` process: a reader thread fills a queue, so a permission request can wait for the owner's
    press without the pipe stalling."""

    def __init__(self, proc: subprocess.Popen, on_request):
        self.proc = proc
        self.on_request = on_request
        self.q: "queue.Queue" = queue.Queue()
        self.closed = False
        self._w = threading.Lock()
        self._id = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        out = self.proc.stdout
        try:
            if out is not None:
                for line in iter(out.readline, ""):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        self.q.put(msg)
        except (OSError, ValueError):
            pass
        finally:
            self.closed = True
            self.q.put(None)

    def send(self, msg: dict) -> None:
        with self._w:
            if self.proc.stdin is None or self.proc.stdin.closed:
                raise _Closed("the harness stdin is closed")
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise _Closed(str(e))

    def request(self, method: str, params: dict) -> int:
        self._id += 1
        rid = self._id
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        return rid

    def reply(self, rid, result: object = None, error: Optional[dict] = None) -> None:
        msg: dict = {"jsonrpc": "2.0", "id": rid}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result if result is not None else {}
        self.send(msg)

    def wait(self, rid: int, timeout: Optional[float] = None) -> dict:
        """The response of request ``rid``: harness requests met on the way (``session/request_permission``) are
        handled and answered, notifications skipped. Raises ``_Closed`` at the end of the pipe, ``TimeoutError`` after
        ``timeout`` seconds (None — wait without a bound)."""
        deadline = None if timeout is None else time.time() + timeout
        while True:
            wait = None
            if deadline is not None:
                wait = deadline - time.time()
                if wait <= 0:
                    raise TimeoutError(f"no answer to request {rid}")
            try:
                msg = self.q.get(timeout=wait)
            except queue.Empty:
                raise TimeoutError(f"no answer to request {rid}")
            if msg is None:
                self.closed = True
                raise _Closed("the harness closed its output")
            if not isinstance(msg, dict):
                continue
            if "method" in msg and "id" in msg:
                try:
                    res = self.on_request(msg)
                except _RpcError as e:
                    self.reply(msg["id"], error={"code": e.code, "message": e.message})
                    continue
                except Exception as e:
                    self.reply(msg["id"], error={"code": -32603, "message": f"{type(e).__name__}: {e}"})
                    continue
                self.reply(msg["id"], result=res)
                continue
            if "method" in msg:
                continue   # a notification (session/update)
            if msg.get("id") == rid:
                return msg


# ── the permission card ─────────────────────────────────────────────────────────────────────────────────────────────────
def _one(s: str) -> str:
    return " ".join(str(s).split())


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n - 1] + "…"


def _detail(raw: object) -> str:
    if not isinstance(raw, dict):
        return ""
    for key in ("command", "path", "file_path"):
        v = raw.get(key)
        if isinstance(v, str) and v.strip():
            return _one(v)
    return ""


def _headline(role: str, tc: dict) -> str:
    """The card's title of a permission request: the role, the tool's title and the command or path — one line of at
    most ``TITLE_MAX`` (300) characters."""
    what = _one(str(tc.get("title") or tc.get("name") or "permission request"))
    head = f"mcode ({role}) asks: {what}"
    detail = _detail(tc.get("rawInput"))
    if detail:
        room = questions.TITLE_MAX - len(head) - 3
        if room > 10:
            head = head + " — " + (detail if len(detail) <= room else detail[:room - 1] + "…")
    return head[:questions.TITLE_MAX]


def _input_text(raw: object) -> str:
    """The request's raw input as the card's text shows it: the command or path first, a write's ``content`` at most
    ``CONTENT_MAX`` (600) characters, the rest as JSON clipped to ``INPUT_MAX``."""
    if raw is None or raw == "" or raw == {}:
        return ""
    if not isinstance(raw, dict):
        return _clip(_one(str(raw)), INPUT_MAX)
    parts: List[str] = []
    shown = set()
    for key in ("command", "path", "file_path"):
        v = raw.get(key)
        if isinstance(v, str) and v.strip():
            parts.append(f"{key}: {_clip(_one(v), INPUT_MAX)}")
            shown.add(key)
    content = raw.get("content")
    if isinstance(content, str) and content:
        parts.append("content: " + content[:CONTENT_MAX] + ("…" if len(content) > CONTENT_MAX else ""))
        shown.add("content")
    rest = {k: v for k, v in raw.items() if k not in shown}
    if rest:
        parts.append("input: " + _clip(json.dumps(rest, ensure_ascii=False), INPUT_MAX))
    return "\n".join(parts)


def _describe(role: str, tc: dict) -> str:
    """The card's text of a permission request: the tool's name and kind and its input clipped."""
    name = _one(str(tc.get("name") or "")) or "tool"
    kind = _one(str(tc.get("kind") or "")) or "other"
    head = f"mcode ({role}) asks to use `{name}` ({kind})."
    inp = _input_text(tc.get("rawInput"))
    return head + ("\n\n" + inp if inp else "")


def _labels(options: List[dict]) -> List[str]:
    """The button labels of the options in their order: the option's ``name``, made unique and clipped to
    ``OPTION_MAX`` (40) characters."""
    out: List[str] = []
    for n, o in enumerate(options, 1):
        base = _one(str(o.get("name") or o.get("optionId") or "")) or f"option {n}"
        label = base if len(base) <= questions.OPTION_MAX else base[:questions.OPTION_MAX - 1] + "…"
        k = 2
        while label in out:
            suffix = f" ({k})"
            label = base[:questions.OPTION_MAX - len(suffix)] + suffix
            k += 1
        out.append(label)
    return out


def _button_options(options: List[dict], questionnaire: bool) -> Tuple[List[dict], Optional[int]]:
    """The spec's options (``{"label", "text"}``: the label is the button, the text its meaning) and the recommended
    option number: the first ``allow_once`` for a permission request, none for mcode's own question."""
    labels = _labels(options)
    spec_opts: List[dict] = []
    rec: Optional[int] = None
    for n, (o, label) in enumerate(zip(options, labels), 1):
        kind = str(o.get("kind") or "")
        if questionnaire:
            mean = QUESTION_CANCEL if kind == "reject_once" else QUESTION_MEANING
        else:
            mean = KIND_MEANING.get(kind, "as mcode asks")
            if rec is None and kind == "allow_once":
                rec = n
        spec_opts.append({"label": label, "text": mean})
    return spec_opts, rec


def build_spec(role: str, tc: dict, options: List[dict], questionnaire: bool) -> dict:
    """The ask spec of one request: one part, the request's options in their order as buttons. A permission request
    carries the role, the tool's title and its command or path (and its input clipped); mcode's own question is the
    title, with no recommended option. Raises ``questions.AskError`` when the card spec is refused."""
    spec_opts, rec = _button_options(options, questionnaire)
    if questionnaire:
        title = _one(str(tc.get("title") or tc.get("name") or ""))[:questions.TITLE_MAX]
        text = ""
    else:
        title = _headline(role, tc)
        text = _describe(role, tc)
    if not title:
        raise questions.AskError("the request has no title for a card")
    part: dict = {"title": title, "text": text, "options": spec_opts}
    if rec:
        part["rec"] = rec
    return questions.check(questions.norm_rec({"context": "", "parts": [part]}))


def place(role: str) -> Tuple[str, str]:
    """(connection, thread) of the card: the thread (or post) of the role's last unread chat event that names a
    connection, else the owner's latest chat word handed to the role (``inbox.owner_at``), else the role's own
    connection and its direct message (empty thread)."""
    try:
        unread = inbox.Inbox(role).unread(ack=False)
    except Exception:
        unread = []
    chat = [e for _, e in unread if e.get("via") and (e.get("thread") or e.get("post"))]
    if chat:
        e = chat[-1]
        return str(e.get("via") or ""), str(e.get("thread") or e.get("post") or "")
    try:
        _at, via, thread = inbox.owner_at(role)
    except Exception:
        via, thread = "", ""
    if via:
        return via, thread
    try:
        conn = connections.own_connection(role)
    except Exception:
        conn = None
    return (str(conn.get("NAME") or "") if conn else ""), ""


def _qid_of(lines: object) -> str:
    if isinstance(lines, str):
        lines = [lines]
    for x in (lines or []):
        m = QID_RE.search(str(x))
        if m:
            return m.group(1)
    return ""


def handle_request(ctx: _Ctx, acp: "_Acp", msg: dict) -> dict:
    """A request of the harness during the turn: ``session/request_permission`` becomes a card and its outcome; any
    other request raises ``_RpcError`` (-32601)."""
    if msg.get("method") != "session/request_permission":
        raise _RpcError(-32601, f"method not supported: {msg.get('method')}")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    return {"outcome": choose(ctx, acp, params)}


def choose(ctx: _Ctx, acp: "_Acp", params: dict) -> dict:
    """One ``session/request_permission``: a card for the owner and the role's confirmers, its answer mapped back to
    the option's ``optionId``; a decline, a free-text answer, an unknown label, no press in time and a card that cannot
    be asked are ``{"outcome": "cancelled"}``."""
    cancelled = {"outcome": "cancelled"}
    tc = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    raw_opts = params.get("options") if isinstance(params.get("options"), list) else []
    options = [o for o in raw_opts if isinstance(o, dict)]
    ids = [str(o.get("optionId") or "") for o in options]
    questionnaire = str(tc.get("kind") or "") == "other" or any(i.startswith("questionnaire:") for i in ids)
    if len(options) < 2 or any(not i for i in ids):
        ctx.log(f"a permission request with {len(options)} option(s), {sum(1 for i in ids if i)} with an optionId, "
                "cannot be a card — answered cancelled")
        return cancelled
    try:
        spec = build_spec(ctx.role, tc, options, questionnaire)
    except questions.AskError as e:
        ctx.log(f"the card cannot be asked ({e}) — answered cancelled")
        return cancelled
    via, thread = place(ctx.role)
    try:
        poster = post.Poster(ctx.role, via or None, warn=ctx.log)
        to = [x for x in connections.confirmers(poster.conn, ctx.role) if x]
        lines = poster.ask(spec, to=",".join(to), channel="dm", thread=thread, ttl=ctx.timeout / 3600.0)
    except Exception as e:
        ctx.log(f"the card could not be posted: {type(e).__name__}: {' '.join(str(e).split())[:200]} — answered cancelled")
        return cancelled
    qid = _qid_of(lines)
    if not qid:
        ctx.log("the card was posted but its question id is missing — answered cancelled")
        return cancelled
    ctx.log(f"card {qid} asked in {thread or 'DM'} via {via or poster.conn.get('NAME', '')} to {','.join(to) or '-'}")
    option_id, cancel_why = _wait(ctx, acp, qid, spec, ids)
    if cancel_why:
        _close(poster, qid, cancel_why, ctx)
    return {"outcome": "selected", "optionId": option_id} if option_id is not None else cancelled


def _match_answer(text: str, declined: bool, answer_head: str, decline_head: str, labels: List[str], ids: List[str]):
    """``("option", optionId)`` | ``("cancelled", why)`` | None (not this question's answer)."""
    if declined:
        return ("cancelled", "the card was declined") if text.startswith(decline_head) else None
    if not text.startswith(answer_head):
        return None
    rest = text[len(answer_head):]
    if inbox.FREE_TEXT_MARK in rest:
        return ("cancelled", "a free-text answer matches no option")
    label = rest.split("\n", 1)[0]
    if label in labels:
        return ("option", ids[labels.index(label)])
    return ("cancelled", f"the answer {label[:60]!r} matches no option")


def _eat(box: inbox.Inbox, line: int, ctx: _Ctx) -> None:
    try:
        if not box.ack_one(line, reader="mcode-acp"):
            ctx.log(f"the answer event (line {line}) stays unread: other events are unread beside it")
    except Exception as e:
        ctx.log(f"the answer event (line {line}) was not consumed: {type(e).__name__}: {e}")


def _close(poster, qid: str, why: str, ctx: _Ctx) -> None:
    try:
        poster.cancel(qid, why)
        ctx.log(f"card {qid} cancelled: {why}")
    except Exception as e:
        ctx.log(f"card {qid} was not cancelled: {type(e).__name__}: {' '.join(str(e).split())[:200]}")


def _wait(ctx: _Ctx, acp: "_Acp", qid: str, spec: dict, ids: List[str]) -> Tuple[Optional[str], str]:
    """Wait for the answer event of the question in the role's inbox: ``(optionId, "")`` for a pressed option;
    ``(None, why)`` when the card must be closed (no press in time, the harness gone); ``(None, "")`` for a decline, a
    free-text answer or a label that is no option. The answer event is consumed only when it is the inbox's single
    visible unread event."""
    box = inbox.Inbox(ctx.role)
    part = spec["parts"][0]
    title = str(part.get("title") or "")
    labels = [str(x) for x in part.get("options") or []]
    dtitle = " ".join(questions.title(spec).split()) or qid
    answer_head = f"answer to {qid} item 1 «{title}»: "
    decline_head = f"question {qid} «{dtitle}» declined by @"
    deadline = time.time() + ctx.timeout
    while True:
        found = None
        for line, e in box.unread(ack=False):
            if e.get("kind") != "answer":
                continue
            got = _match_answer(str(e.get("text") or ""), bool(e.get("declined")), answer_head, decline_head, labels, ids)
            if got is not None:
                found = (line, got)
                break
        if found is not None:
            line, got = found
            _eat(box, line, ctx)
            if got[0] == "option":
                ctx.log(f"card {qid}: {got[1]}")
                return got[1], ""
            ctx.log(f"card {qid}: {got[1]} — answered cancelled")
            return None, ""
        if acp.closed:
            ctx.log(f"card {qid}: mcode went away while the card waited")
            return None, "mcode ended the turn before an answer"
        left = deadline - time.time()
        if left <= 0:
            return None, f"no press within {ctx.timeout:g} s"
        time.sleep(min(ctx.poll, left))
