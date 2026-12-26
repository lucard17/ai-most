"""The wake courier: a loopback server that stands in for the model of one ``claude -p`` (spec: delivery — "The idle wake
is sent through a local courier, not a model", "The courier answers one scripted turn and nothing else").

An inter-session message can only be sent by the harness's own process (it alone holds the sender's token), and the
harness takes the address of its model from its settings. So the dispatcher runs ``claude -p`` at this server, which
answers the one scripted turn the wake needs — load ``SendMessage`` if the tool list lacks it, send the message the
dispatcher asked for, end with ``done`` or ``error: …`` — and costs no tokens and no provider.

The turn is a pure function of the request body (``decide``): the target and the text are in the prompt line
``AIMOST_WAKE {"id", "to", "text"}``. The server is closed on every side: it binds 127.0.0.1 only, connects nowhere,
holds no real credential (only the dummy key it minted, compared in constant time), answers two routes, refuses a
foreign ``Host`` and a body over 16 MiB, and produces a tool use only for a session name and a wake message. The
verdict of a turn that ends is kept by the wake id for the dispatcher to take; the thread lives in the dispatcher.
"""

from __future__ import annotations

import atexit
import hmac
import json
import os
import re
import secrets
import socket
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

from . import paths, turn_origin
from .adapters.claude import DROP_ENV, PROVIDER_ENV   # the one lists: the dispatcher's start-up line and the launches read them too
from .inbox import NAME_RE

HOST = "127.0.0.1"
MAX_BODY = 16 * 1024 * 1024
DRAIN_MAX = 64 * 1024   # a refused request body read before the close, at most
MAX_TEXT = 300
MAX_CONNECTIONS = 32   # at once; a connection over it is closed unanswered (a flood must not eat the dispatcher's descriptors)
READ_TIMEOUT = 5.0     # seconds a client may take to send its header and its body — the harness is on the same machine
STUB_MODEL = "wake-courier"
LINE_TAG = "AIMOST_WAKE "

# credentials and provider switches the courier's launch must not be offered (the courier never talks to a provider)
_STRIP_NAMES = ("AIMOST_ROLE",)


@dataclass
class Turn:
    """What the courier answers: a final ``text``, or a ``tool`` use with its ``input``; ``verdict`` (``ok``, ``target``,
    ``protocol``) is set when the turn is the one that ends a wake, for the wake ``wake_id``."""
    text: Optional[str] = None
    tool: Optional[str] = None
    input: dict = field(default_factory=dict)
    verdict: Optional[str] = None
    wake_id: Optional[str] = None
    detail: str = ""


# ── the script ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def prompt_line(wake_id: str, to: str, text: str) -> str:
    return LINE_TAG + json.dumps({"id": wake_id, "to": to, "text": text}, ensure_ascii=False)


def _blocks(content) -> List[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _texts(content) -> str:
    return "".join(str(b.get("text") or "") for b in _blocks(content) if b.get("type") == "text")


def _messages(body: dict) -> List[dict]:
    m = body.get("messages")
    return [x for x in m if isinstance(x, dict)] if isinstance(m, list) else []


def _wake_line(body: dict) -> Optional[dict]:
    """The json of the first ``AIMOST_WAKE`` line of the first user message, when it is an object with ``id``, ``to`` and
    ``text``."""
    for m in _messages(body):
        if m.get("role") != "user":
            continue
        for b in _blocks(m.get("content")):
            for line in str(b.get("text") or "").splitlines():
                if line.startswith(LINE_TAG):
                    try:
                        w = json.loads(line[len(LINE_TAG):])
                    except ValueError:
                        continue
                    if isinstance(w, dict) and all(isinstance(w.get(k), str) for k in ("id", "to", "text")):
                        return w
        return None   # only the first user message carries the prompt
    return None


def _flat(s: str) -> str:
    return " ".join(s.split())[:MAX_TEXT]


def _valid(w: dict) -> Optional[str]:
    """Why a wake line must not become a tool use — or None."""
    to, text = w["to"], w["text"]
    address = to.startswith("uds:") and len(to) > 4 and to[4] == "/" and len(to) <= 300 \
        and not any(c in to for c in "\r\n\t ")
    if not address and (not NAME_RE.fullmatch(to) or to.startswith(".")):   # fullmatch: `$` would let a final newline through
        return "the target is not a session name or uds address"
    if not text.startswith(turn_origin.WAKE_PREFIX) or "\n" in text or "\r" in text or len(text) >= MAX_TEXT:
        return "the message is not one wake line"
    return None


def _tool_uses(body: dict) -> List[dict]:
    return [b for m in _messages(body) if m.get("role") == "assistant" for b in _blocks(m.get("content"))
            if b.get("type") == "tool_use"]


def decide(body: dict) -> Turn:
    """The scripted turn for one request body (spec: the courier answers one scripted turn)."""
    w = _wake_line(body if isinstance(body, dict) else {})
    if w is None:
        return Turn(text="no wake request here")
    wid = w["id"][:80]
    bad = _valid(w)
    if bad:
        return Turn(text=f"error: {bad}", verdict="protocol", wake_id=wid, detail=bad)
    uses = _tool_uses(body)
    sends = [u for u in uses if u.get("name") == "SendMessage"]
    if sends:
        return _final(body, wid, {str(u.get("id")) for u in sends})
    names = {t.get("name") for t in body.get("tools") or [] if isinstance(t, dict)}
    if "SendMessage" in names:
        return Turn(tool="SendMessage", input={"to": w["to"], "message": w["text"]})
    if "ToolSearch" in names and not any(u.get("name") == "ToolSearch" for u in uses):
        return Turn(tool="ToolSearch", input={"query": "select:SendMessage", "max_results": 1})
    return Turn(text="error: SendMessage is not available", verdict="protocol", wake_id=wid,
                detail="SendMessage is not available")


def _final(body: dict, wid: str, ids: set) -> Turn:
    """The end of the turn from the result of the ``SendMessage`` use: parsed whole, cut only for the text."""
    last = _messages(body)[-1] if _messages(body) else {}
    results = [b for b in _blocks(last.get("content")) if b.get("type") == "tool_result"]
    mine = [b for b in results if str(b.get("tool_use_id")) in ids] or results
    raw = "".join(_texts(b.get("content")) for b in mine)
    try:
        r = json.loads(raw)
    except ValueError:
        r = None
    if isinstance(r, dict) and isinstance(r.get("success"), bool):
        if r["success"]:
            return Turn(text="done", verdict="ok", wake_id=wid)
        d = _flat(raw)
        return Turn(text="error: " + d, verdict="target", wake_id=wid, detail=d)
    d = _flat(raw) or "no result"
    return Turn(text="error: " + d, verdict="protocol", wake_id=wid, detail=d)


# ── the verdicts ───────────────────────────────────────────────────────────────────────────────────────────────────────
_lock = threading.Lock()
_verdicts: Dict[str, Tuple[str, str]] = {}


def record(t: Turn) -> None:
    """Keep the verdict of a turn that ended; a ``protocol`` one never overwrites a real answer (a side request of the
    harness that quotes the prompt would otherwise turn a delivered wake into a fault)."""
    if not t.verdict or not t.wake_id:
        return
    with _lock:
        if t.verdict == "protocol" and t.wake_id in _verdicts:
            return
        _verdicts[t.wake_id] = (t.verdict, t.detail)
        while len(_verdicts) > 1000:   # a verdict nobody takes (a crashed dispatcher pass) does not pile up
            _verdicts.pop(next(iter(_verdicts)))


def take(wake_id: str) -> Optional[Tuple[str, str]]:
    """(verdict, detail) of a wake, once; None when no turn of it ended."""
    with _lock:
        return _verdicts.pop(wake_id, None)


def new_wake_id() -> str:
    return secrets.token_hex(8)


# ── the wire ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _events(t: Turn, model: str) -> List[Tuple[str, dict]]:
    usage = {"input_tokens": 1, "output_tokens": 1}
    if t.tool:
        block = {"type": "tool_use", "id": "toolu_stub_" + t.tool.lower(), "name": t.tool, "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(t.input)}
        stop = "tool_use"
    else:
        block = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": t.text or ""}
        stop = "end_turn"
    return [("message_start", {"type": "message_start", "message": {
                "id": "msg_stub", "type": "message", "role": "assistant", "model": model, "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": usage}}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                               "usage": {"output_tokens": 1}}),
            ("message_stop", {"type": "message_stop"})]


def _message(t: Turn, model: str) -> dict:
    content = ([{"type": "tool_use", "id": "toolu_stub_" + t.tool.lower(), "name": t.tool, "input": t.input}]
               if t.tool else [{"type": "text", "text": t.text or ""}])
    return {"id": "msg_stub", "type": "message", "role": "assistant", "model": model, "content": content,
            "stop_reason": "tool_use" if t.tool else "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


_stats = {"refused_key": 0}
_key = ""
observer = None   # a callable (body, turn) — the live check watches the real harness through it; never set in service


class _Handler(BaseHTTPRequestHandler):
    timeout = READ_TIMEOUT        # per read: a stalled client
    total_timeout = READ_TIMEOUT  # per connection: a client that dribbles bytes never trips the per-read one
    server_version = "wake-courier"

    def setup(self) -> None:
        super().setup()
        # the whole request (header and body) must arrive within the total: the timer closes the socket under a reader
        self._deadline = threading.Timer(self.total_timeout, self._expire, (self.request,))
        self._deadline.daemon = True
        self._deadline.start()

    @staticmethod
    def _expire(sock) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self) -> None:
        self._deadline.cancel()
        super().finish()

    def log_message(self, *a) -> None:   # no line of the access log: a header value must never reach any log
        pass

    def _drain(self) -> None:
        """On Windows a refusal before the request's body was read reads a small body anyway: a socket closed there with
        unread bytes is reset at once, and the client sees the reset instead of the answer. POSIX answers unread."""
        if getattr(self, "_body_read", False):
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (ValueError, AttributeError):
            return
        if 0 < n <= DRAIN_MAX:
            try:
                self.connection.settimeout(1)
                self.rfile.read(n)
            except OSError:
                pass

    def _send(self, code: int, body: bytes = b"", ctype: str = "application/json") -> None:
        if code >= 400 and code != 408 and os.name == "nt":   # 408: the body did not come, there is nothing to wait for
            self._drain()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _route(self) -> Optional[str]:
        p = self.path.split("?", 1)[0]
        return p if p in ("/v1/messages", "/v1/messages/count_tokens") else None

    def _other(self) -> None:
        self._send(404 if self._route() is None else 405)

    do_GET = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _other

    def _key_ok(self) -> bool:
        """Every credential the request carries must be the dummy key, and one must be there."""
        given = []
        if self.headers.get("x-api-key") is not None:
            given.append(self.headers["x-api-key"])
        auth = self.headers.get("Authorization")
        if auth is not None:
            given.append(auth[7:] if auth.lower().startswith("bearer ") else auth)
        want = _key.encode()
        return bool(given) and bool(want) and all(hmac.compare_digest(g.encode(), want) for g in given)

    def do_POST(self) -> None:
        route = self._route()
        if route is None:
            return self._send(404)
        if len(self.headers.get_all("Host") or []) != 1 or self.headers["Host"] != \
                f"{HOST}:{self.server.server_address[1]}":   # type: ignore[attr-defined]
            return self._send(421)
        if any(len(self.headers.get_all(h) or []) > 1 for h in ("x-api-key", "Authorization", "Content-Length")):
            return self._send(400)   # a second value would be skipped by one check and honoured by another
        if not self._key_ok():
            with _lock:
                _stats["refused_key"] += 1
            return self._send(401)
        try:
            n = int(self.headers.get("Content-Length") or "")
        except ValueError:
            return self._send(411)
        if n < 0:
            return self._send(400)
        if n > MAX_BODY:
            return self._send(413)
        try:
            data = self.rfile.read(n)
            self._body_read = True
        except (socket.timeout, OSError):
            return self._send(408)
        if len(data) < n:
            return self._send(400)
        try:
            body = json.loads(data or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._send(400)
        if route.endswith("/count_tokens"):
            return self._send(200, b'{"input_tokens": 1}')
        t = decide(body)
        record(t)
        if observer is not None:
            try:
                observer(body, t)
            except Exception:
                pass
        model = str(body.get("model") or STUB_MODEL)[:100]
        if body.get("stream") is True:
            out = "".join(f"event: {n_}\ndata: {json.dumps(d)}\n\n" for n_, d in _events(t, model)).encode()
            return self._send(200, out, "text/event-stream")
        self._send(200, json.dumps(_message(t, model)).encode())


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, *a, **kw) -> None:
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*a, **kw)

    def process_request(self, request, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            return self.shutdown_request(request)   # no thread, no handler: the descriptor goes back at once
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionError, socket.timeout)):
            return   # a client that went away is no news; anything else keeps its traceback
        super().handle_error(request, client_address)


_server: Optional[_Server] = None
_registered = False
_thread: Optional[threading.Thread] = None


def alive() -> bool:
    return _thread is not None and _thread.is_alive()


def key() -> str:
    """The dummy key of this process (minted at the first start); valid only against the courier."""
    return _key


def stats() -> dict:
    with _lock:
        return dict(_stats)


def address() -> Optional[Tuple[str, int]]:
    return (HOST, _server.server_address[1]) if _server is not None else None


# every variable the harness reads that can authenticate or redirect a call to a provider; the owner's own settings
# ``env`` may carry any of them, and the harness merges ``--settings`` over it, so the courier's file blanks them
_NEUTRAL = ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "AWS_BEARER_TOKEN_BEDROCK",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
            "ANTHROPIC_BEDROCK_BASE_URL", "ANTHROPIC_VERTEX_BASE_URL", "ANTHROPIC_FOUNDRY_BASE_URL")
SETTING_SOURCES = "project"   # not ``user``: the owner's ~/.claude/settings.json is not read by the courier's launch


def settings_path(pid: Optional[int] = None) -> Path:
    """The settings file of one dispatcher process (``dispatch serve`` and a one-shot ``dispatch once`` have each their own
    port and key, so each its own file)."""
    return paths.private_dir(paths.state_dir() / "wake") / f"courier-settings-{os.getpid() if pid is None else pid}.json"


def _settings(port: int) -> dict:
    env = {k: "" for k in _NEUTRAL}
    env.update({"ANTHROPIC_BASE_URL": f"http://{HOST}:{port}", "ANTHROPIC_API_KEY": _key,
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                # the owner's own settings may carry a proxy: none stands in the way of the loopback address
                "NO_PROXY": f"{HOST},localhost", "no_proxy": f"{HOST},localhost",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": STUB_MODEL})
    return {"env": env, "model": STUB_MODEL, "disableAllHooks": True}


def write_settings() -> Path:
    """This process's own ``--settings`` file (0600), rewritten only when the port or the key changed."""
    f = settings_path()
    want = json.dumps(_settings(_server.server_address[1] if _server else 0), sort_keys=True)
    try:
        if f.read_text(encoding="utf-8") == want:
            return f
    except OSError:
        pass
    tmp = f.with_name(f.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(want)
    os.chmod(tmp, 0o600)
    tmp.replace(f)
    return f


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        from . import winexec
        return winexec.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True   # exists, not ours
    return True


def _sweep_settings() -> None:
    """Remove the files of processes that are gone (a crash leaves its file behind)."""
    for f in settings_path(0).parent.glob("courier-settings-*.json*"):
        m = re.match(r"courier-settings-(\d+)\.json", f.name)
        if m and int(m.group(1)) != os.getpid() and not _pid_alive(int(m.group(1))):
            try:
                f.unlink()
            except OSError:
                pass


def _remove_settings() -> None:
    try:
        settings_path().unlink()
    except OSError:
        pass


def start() -> int:
    """Start the server thread when it is not alive (a dead one is started again on a new port and its settings file
    rewritten); returns the port."""
    global _server, _thread, _key, _registered
    with _lock:
        if alive() and _server is not None:
            write_settings()   # one read and compare; restores a file another process swept
            return _server.server_address[1]
        if _server is not None:
            try:
                _server.server_close()
            except OSError:
                pass
        if not _key:
            _key = secrets.token_urlsafe(24)
        _server = _Server((HOST, 0), _Handler)
        _thread = threading.Thread(target=lambda s=_server: s.serve_forever(poll_interval=0.05), name="wake-courier",
                                   daemon=True)
        _thread.start()
        port = _server.server_address[1]
    write_settings()
    _sweep_settings()
    if not _registered:
        _registered = True
        atexit.register(_remove_settings)
    return port


def stop() -> None:
    """Stop the server (tests; the dispatcher's thread simply ends with the process)."""
    global _server, _thread
    with _lock:
        srv, _server, _thread = _server, None, None
        _stats["refused_key"] = 0
    if srv is not None:
        srv.shutdown()
        srv.server_close()


def _shutdown_for_test() -> None:
    """Kill the serving loop as a crash would, leaving the module's handles in place."""
    if _server is not None:
        _server.shutdown()
        if _thread is not None:
            _thread.join(5)


def launch_argv(claude: str, wake_id: str, to: str, text: str) -> List[str]:
    """The courier's ``claude -p``: its own settings only, the bypass mode the model messenger had, the wake line."""
    return [claude, "-p", "--setting-sources", SETTING_SOURCES, "--settings", str(settings_path()),
            "--model", STUB_MODEL, "--permission-mode",
            "bypassPermissions", prompt_line(wake_id, to, text)]


def launch_env(base: Mapping[str, str]) -> Dict[str, str]:
    """The environment of the courier's ``claude -p``: the dispatcher's own, without any credential or provider switch
    (the settings file carries the only key), without the variables the bundled ``claude`` adapter keeps away from its
    launches (``DROP_ENV``, e.g. a proxy the dispatcher's unit carries for another harness) and without the role of the
    dispatcher."""
    return {k: v for k, v in base.items()
            if k not in _STRIP_NAMES and not k.startswith(PROVIDER_ENV) and not k.upper().startswith(DROP_ENV)}
