"""The bundled ``claude`` adapter: Claude Code's session registry and transcripts. The mechanics are the dispatcher's
closed launch of today — ``claude --bg <owner flags> -n <role> [--settings s] --resume <id> [--model m] /ai-most:inbox`` from the
session's own directory — moved behind the adapter interface."""

from __future__ import annotations

import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

NAME = "claude"
MODEL_FLAG = "--model"
# The harness's provider and credential variables (names and prefixes): the dispatcher does not pass them on to a launch,
# the courier's launch strips them, and the start-up line names those the dispatcher's own environment carries.
PROVIDER_ENV = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "AWS_BEARER_", "CLAUDE_CODE_OAUTH_TOKEN")
# Variables the dispatcher's environment may carry for another harness (a proxy for `codex`) that Claude Code has no
# need of for its providers: the dispatcher never passes them to a launch of a `claude` role, and neither does the
# courier or the model messenger.
# ``CLAUDE_CODE_DISABLE_AGENT_VIEW``: a role's tab may run with it (no /background there); a claude the bridge starts from
# that tab — the agents list, a resume, the courier — must not inherit it, or ``claude agents``/``--bg`` refuse.
DROP_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "CLAUDE_CODE_DISABLE_AGENT_VIEW")


def clean_env(base=None) -> dict:
    """``base`` (default: this process's environment) without the variables in ``DROP_ENV`` — for every ``claude`` the
    bridge runs outside the dispatcher's launch rule (the agents list, ``--version``)."""
    base = os.environ if base is None else base
    return {k: v for k, v in base.items() if not k.upper().startswith(DROP_ENV)}
# ``claude --bg`` only hands the session to the harness's daemon and exits: no memory cap on its scope bounds the session.
HANDS_OFF = True
# The user unit that hosts that daemon under the owner's memory cap (``bgdaemon``): started before a resume.
DAEMON_UNIT = "aimost-claude-daemon.service"
# Session commands the harness's tools print into the pane: they are not the owner typing (see ``turn_origin``).
LIFECYCLE = ("wake-up", "compact", "self-compact")
# What a nudge that was not read may mean here: Claude Code holds an inbound inter-session message for review when the
# sender's permission mode class differs. The dispatcher names it in the log and the decision log of an unread nudge.
UNREAD_HINT = {"key": "crossSessionInbound",
               "text": "a held inbound message? the receiver gates cross-session messages unless its settings "
                       "accept them (crossSessionInbound) or match the sender's permission mode"}


# ── the facts the authority guards read (a hook reads them from this module without calling a discovered adapter) ────
def _paths_of(key: str):
    """A path reader for a writing tool whose input names the file under ``key``; None when it does not."""
    def read(tool_input: dict, cwd: Optional[str]) -> Optional[List[str]]:
        v = tool_input.get(key) if isinstance(tool_input, dict) else None
        return [v] if isinstance(v, str) and v else None
    return read


# Tools that write a file or run a command: ``"shell"`` — the input carries a command the bridge's read-only list
# judges; a function — the paths the call writes (None: cannot read them).
WRITE_TOOLS = {"Bash": "shell", "Edit": _paths_of("file_path"), "Write": _paths_of("file_path"),
               "NotebookEdit": _paths_of("notebook_path")}
# Tools known never to write a file, run a command or send anything outside the session. Left out on purpose: Task and
# Agent (a subagent runs tools of its own), Skill and SlashCommand, KillShell, SendMessage, Monitor, the cron and
# wake-up tools, TaskStop, Workflow, the worktree and plan-mode tools, and every MCP tool.
READ_TOOLS = ("Read", "Grep", "Glob", "LS", "NotebookRead", "WebSearch", "WebFetch", "TodoWrite", "BashOutput",
              "ExitPlanMode", "AskUserQuestion", "ToolSearch", "ListAgents")
# The terminal question dialog: a dialog the ask guard lets through is written into the question registry and mirrored
# in chat (questions spec, "A question asked in the terminal gets a mirror card").
QUESTION_TOOLS = ("AskUserQuestion",)


def role_of(hook_input: dict) -> Optional[str]:
    """``AIMOST_ROLE``, else the last custom title of the session's transcript (read, with its cache, by ``claude_store``)."""
    if os.environ.get("AIMOST_ROLE"):
        return os.environ["AIMOST_ROLE"]
    from .. import claude_store
    return claude_store.title(str((hook_input or {}).get("session_id") or ""))


def turn_origin(hook_input: dict, since: float) -> str:
    """Who started the current turn, from the transcript: ``owner`` when the owner typed into the terminal at or after
    ``since`` (a turn they started after the mark, or input typed mid-turn; a text a tool typed and listed is
    neither); ``scheduled`` when a scheduled prompt
    (``CronCreate``, ``/loop``) started it and the owner has not typed since; ``system`` for a prompt the harness or a
    program put in (a cross-session delivery notice, ``claude -p``, a kind not known here) or a text a tool typed and
    listed (``typed-auto.jsonl``), the same; ``unknown`` otherwise — including for a
    chat-started turn (``owner_chat`` is never answered: the ``.chat`` mark is the source for Claude Code) and for a
    turn a session's message started (the marks decide). With ``since`` 0 nothing is read and the answer is
    ``unknown``: the peer guard asks so on every writing call of an unmarked turn, and a transcript's tail costs tens of
    milliseconds. Never raises."""
    try:
        tp = (hook_input or {}).get("transcript_path") or ""
        if not tp or not since or not os.path.isfile(tp):
            return "unknown"
        from .. import turn_origin as reader
        kind, start = reader.origin(tp)
        listed = kind == "human" and reader.tool_started(tp)
        if reader.owner_typed_since(tp, since) or (kind == "human" and start >= int(since) and not listed):
            return "owner"
        if kind in ("scheduled", "system"):
            return kind
        if listed:      # a text a tool typed and listed started the turn: not the owner's word
            return "system"
    except Exception:
        pass
    return "unknown"


def refuse(reason: str) -> Tuple[str, str, int]:
    """The refusal of a tool call: the ``permissionDecision: deny`` JSON on stdout, exit code 0."""
    import json
    return (json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                               "permissionDecisionReason": reason}}, ensure_ascii=False), "", 0)


def find(name: str) -> Optional[str]:
    """The newest session whose latest title (the transcripts' custom title) is ``name`` (``claude_store.session_of``),
    followed along its ``continued-in`` records to the latest session of the chain — for ``--resume`` both sessions
    may be closed and the latest conversation is the one to bring back; a link whose transcript is gone, whose title is
    not ``name``, or a cycle stops the walk and answers the last session of the role found so far."""
    from .. import claude_store
    got = claude_store.session_of(name)
    if not got:
        return None
    first = sid = got[0].stem
    seen = {sid}
    tp = got[0]
    while True:
        nxt = claude_store.continued_in(tp)
        if not nxt:
            return sid
        if nxt in seen:
            return first
        ntp = claude_store.transcript_of(nxt)
        if not ntp or claude_store.title(nxt) != name:
            return sid
        seen.add(nxt)
        sid, tp = nxt, ntp


def session_dir(sid: str) -> str:
    """Directory to resume in: ``--resume`` looks the session up in the project of the current directory."""
    from .. import claude_store
    p = claude_store.transcript_of(sid)
    if p:
        cwd = claude_store.first_cwd(p, 50, os.path.isdir)
        if cwd:
            return cwd
    return os.path.expanduser("~")


_snap: dict = {}
_snap_lock = threading.Lock()


def _sid(a: dict) -> str:
    return str(a.get("sessionId") or a.get("id") or "")


def _mark_superseded(rows: list) -> list:
    """Live rows (``status`` not None) whose conversation was continued in another live session of the same name
    carry ``superseded_in`` — that session's id. The chain of such links must end at a live row of the role; a cycle,
    a target of another name or a target that is not live leaves the row current. Rows are copied, so the snapshot
    keeps what the harness printed."""
    from .. import claude_store
    live = {}
    for a in rows:
        if isinstance(a, dict) and a.get("status") is not None:
            sid = _sid(a)
            if sid:
                live[sid] = a
    nxt_of: dict = {}
    for sid, a in live.items():
        tp = claude_store.transcript_of(sid)
        nxt = claude_store.continued_in(tp) if tp else ""
        if nxt and nxt != sid and nxt in live and str(live[nxt].get("name") or "") == str(a.get("name") or ""):
            nxt_of[sid] = nxt

    def ends_at_current(start: str) -> bool:
        seen, cur = set(), start
        while cur in nxt_of:
            if cur in seen:
                return False   # a cycle: nothing is hidden and the ambiguous-session rule still sees both
            seen.add(cur)
            cur = nxt_of[cur]
        return True

    marked = {sid: nxt for sid, nxt in nxt_of.items() if ends_at_current(sid)}
    out = []
    for a in rows:
        if not isinstance(a, dict):
            out.append(a)
            continue
        r = dict(a)
        if _sid(r) in marked and not r.get("superseded_in"):
            r["superseded_in"] = marked[_sid(r)]
        out.append(r)
    return out


def agents() -> Optional[list]:
    """``claude agents --json`` as one snapshot: kept ``AIMOST_LIVE_TTL_S`` seconds (10), so the roles of a pass cost one
    query and not one each; live rows whose conversation was continued in another live session of the same name carry
    ``superseded_in`` (that session's id), computed with the snapshot. [] without Claude Code installed; None when the
    query did not answer (kept the same way)."""
    from .. import claude_store, dispatch
    ttl = dispatch._env_f("AIMOST_LIVE_TTL_S", 10)
    with _snap_lock:
        key = dispatch.claude_bin()   # a snapshot is of one binary's answer
        if not (_snap.get("key") == key and time.monotonic() - _snap["t"] < ttl):
            v = claude_store.agents_list(dispatch.claude_bin())
            _snap.update(key=key, t=time.monotonic(), v=v, m=None if v is None else _mark_superseded(v))
        return _snap["m"]


_role_sessions: dict = {}   # session id → whether its transcript says it started as an agent role (written once, at its start)


def _is_role_session(sid: str) -> bool:
    from .. import claude_store
    if sid in _role_sessions:
        return _role_sessions[sid]
    tp = claude_store.transcript_of(sid)
    if not tp:
        return False
    # transcripts grow to hundreds of MB: never read one whole (the service has a memory cap)
    got = _role_sessions[sid] = claude_store.file_has(tp, '"agentSetting":"')
    return got


def sessions() -> Optional[list]:
    """The live sessions as neutral rows — ``name``, ``status`` (idle | busy | waiting), ``waiting_for``, ``cwd``,
    ``background`` (nobody reads its terminal), ``role_session`` (started as an agent role) — from the same snapshot as
    ``live``; ``session_id`` rides along for the waiting reminder, ``started_at`` (the harness's ``startedAt``) and
    ``last_active_at`` (the transcript's modification time), epoch seconds, when known, and ``superseded_in`` (the
    live session the conversation was continued in) for a superseded row, which stays listed. A finished background
    session (no status) is not live and is not listed. None when the query did not answer."""
    from .. import claude_store
    lst = agents()
    if lst is None:
        return None
    rows = []
    for a in lst:
        if not isinstance(a, dict) or not a.get("name") or a.get("status") not in ("idle", "busy", "waiting"):
            continue
        bg = a.get("kind") == "background"
        sid = _sid(a)
        row = {"name": a["name"], "status": a["status"], "waiting_for": str(a.get("waitingFor") or ""),
               "cwd": str(a.get("cwd") or ""), "background": bg,
               "role_session": bool(sid) and not bg and _is_role_session(sid), "session_id": sid}
        if a.get("superseded_in"):
            row["superseded_in"] = str(a["superseded_in"])
        st = a.get("startedAt")
        if isinstance(st, (int, float)) and not isinstance(st, bool) and st > 0:
            row["started_at"] = int(st / 1000) if st > 1e11 else int(st)   # the harness counts milliseconds
        la = claude_store.last_active(sid) if sid else None
        if la is not None:
            row["last_active_at"] = la
        rows.append(row)
    return rows


def live(name: str) -> Optional[str]:
    """``none`` | ``idle`` | ``busy`` | ``waiting`` from ``claude agents --json``; None when the query did not answer.
    ``busy`` is ``idle`` when the turn has ended or the transcript has been silent for ``AIMOST_BUSY_QUIET_S`` (120 s):
    the "busy" is then background work after the turn."""
    from .. import claude_store, dispatch, turn_origin
    lst = agents()
    if lst is None:
        return None
    st = dispatch.status(lst, name)
    if st != "busy":
        return st
    sid = _sid((dispatch.live(lst, name) or [{}])[0])
    tp = claude_store.transcript_of(sid)
    age = int(time.time()) - int(tp.stat().st_mtime) if tp else 0
    if tp:   # the conversation's own silence, not the file's: background agents keep the file changing
        q = turn_origin.quiet_for(str(tp))
        if q is not None:
            age = q
    if tp and turn_origin.turn_ended(str(tp)):
        dispatch.log(f"{name}: busy, but the turn has ended — waking by message")
        return "idle"
    if age >= dispatch._env_f("AIMOST_BUSY_QUIET_S", 120):
        dispatch.log(f"{name}: busy, but the transcript has been silent for {age} s — waking by message")
        return "idle"
    return st


WAKE_WORD = "/ai-most:inbox"   # the resume's first prompt: the plugin's own command by its full name


def hint(name: str) -> str:
    return f"`claude -n {name}` in its directory, or `aimost wake add {name} --relaunch on`"


def wake(name: str, *, model: Optional[str], args: List[str], flags: dict, unread: int) -> Optional[Tuple[List[str], str]]:
    from .. import dispatch
    sid = find(name)
    if not sid:
        return None
    argv = [dispatch.claude_bin(), "--bg"] + [str(x) for x in flags.get("args") or []] + ["-n", name]
    if flags.get("settings"):
        argv += ["--settings", str(flags["settings"])]
    argv += ["--resume", sid] + [str(x) for x in args]
    if model:
        argv += [MODEL_FLAG, model]
    # the plugin's full command name: a bare ``/inbox`` as the first prompt of ``claude --bg --resume`` is not resolved to
    # the plugin's command ("Unknown command"); the unread count does not ride in it
    argv.append(WAKE_WORD)
    return argv, session_dir(sid)


# ── the nudge: a message to a live idle session, sent by the courier or the model messenger ──────────────────────────
_ver: dict = {"read": False, "current": None}


def _forget_version() -> None:
    """A dispatcher start, for the version guard: the installed version is read again at the next courier wake."""
    _ver.update(read=False, current=None)


def _wake_dir() -> str:
    from .. import paths
    return paths.private_dir(paths.state_dir() / "wake").as_posix()


def _courier_file() -> Path:
    return Path(_wake_dir()) / "courier.json"


def _claude_version() -> Optional[str]:
    """``claude --version``, bounded; None when it did not answer (never fatal)."""
    from .. import dispatch
    try:
        r = subprocess.run([dispatch.claude_bin(), "--version"], capture_output=True, text=True, timeout=10,
                           env=clean_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = r.stdout.strip()
    return " ".join(out.split())[:80] if r.returncode == 0 and out else None


def _version_change(force: bool = False) -> Optional[Tuple[str, str]]:
    """(the version the courier was verified under, the installed one) when they differ — logged once for that change
    (remembered in the record, so a restart does not repeat it); None when equal, unrecorded or unreadable. The
    installed version is read once per dispatcher start, and again on ``force`` (after a courier failure)."""
    from .. import dispatch
    if force or not _ver["read"]:
        _ver["read"] = True
        _ver["current"] = _claude_version()
    cur = _ver["current"]
    rec = dispatch._read_json(_courier_file())
    old = rec.get("version")
    if not cur or not isinstance(old, str) or cur == old:
        return None
    if rec.get("noticed") != cur:
        dispatch.log(f"claude changed from {old} to {cur}; the courier is unverified")
        rec["noticed"] = cur
        dispatch._write_json(_courier_file(), rec)
    return old, cur


def _record_version() -> None:
    """A courier wake succeeded under the installed version: that is the version it is verified against."""
    from .. import dispatch
    cur = _ver["current"]
    if cur and dispatch._read_json(_courier_file()).get("version") != cur:
        dispatch._write_json(_courier_file(), {"version": cur, "verified": int(time.time())})


def _nudge_target(name: str) -> str:
    """Where a nudge is addressed: the peer socket of the one current live session of the role (``uds:<socket>``)
    from the harness's session registry, so a same-named superseded process cannot receive it; the role's name when
    there is no single current session with a known socket."""
    try:
        from .. import claude_store
        rows = [a for a in agents() or [] if isinstance(a, dict) and a.get("name") == name
                and a.get("status") is not None and not a.get("superseded_in")]
        if len(rows) == 1:
            sock = claude_store.messaging_socket(_sid(rows[0]))
            if sock:
                return "uds:" + sock
    except Exception:
        pass
    return name


def _courier_nudge(name: str, text: str):
    """One message through the courier: ``ok``; ``("target", tool result)`` when the target refused (a missing
    session — the courier did its whole turn); or ``("fault", note)`` (the courier is at fault: no verdict, a protocol
    verdict, a launch that never reached it). The outcome is the courier's verdict, never the exit code of ``claude -p``."""
    from .. import dispatch, wakecourier
    wid = wakecourier.new_wake_id()
    _version_change()
    try:
        wakecourier.start()
        argv = wakecourier.launch_argv(dispatch.claude_bin(), wid, _nudge_target(name), text)
        env = wakecourier.launch_env(os.environ)
        env.update(_session_env(name))
        rc = dispatch.wake_run(name, argv, cwd=_wake_dir(), timeout=dispatch.wake_timeout(), env=env)
        v = wakecourier.take(wid)
    except OSError as e:
        rc, v = 127, None
        why = f"the courier did not start ({e})"
    else:
        why = ""
    if v is not None and v[0] == "ok":
        _record_version()
        return "ok"
    if v is not None and v[0] == "target":
        return "target", v[1] or "no detail"
    if not why:
        why = f"protocol: {v[1]}" if v is not None else \
            (f"claude -p timed out after {dispatch.wake_timeout():g} s" if rc == 124 else f"no verdict, claude -p exit {rc}")
    chg = _version_change(force=True)
    chg_note = f"after the claude change {chg[0]} → {chg[1]}" if chg else ""
    dispatch.log(f"wake {name} — courier fault: {why}" + (f" ({chg_note})" if chg_note else ""))
    note = ("the harness has probably changed what it sends or expects; the model messenger delivers the wakes "
            "meanwhile and costs tokens; `AIMOST_WAKE_COURIER=model` makes it the only path until the courier is fixed"
            + (f"; {chg_note}" if chg_note else ""))
    return "fault", note


def _model_nudge(name: str, text: str):
    """One message by a short ``claude -p`` run on a cheap model that is told to send it with ``SendMessage``; it carries
    ``$AIMOST_WAKE_ARGS`` and the role's ``--settings`` so it runs where the role runs."""
    from .. import dispatch
    model = os.environ.get("AIMOST_WAKE_MODEL", "haiku")
    target = _nudge_target(name)
    where = f"at address '{target}'" if target != name else f"to the local session named '{name}'"
    prompt = (f"Load tools via ToolSearch 'select:SendMessage,ListAgents'. Send exactly one SendMessage {where} "
              f"with text: '{text}'. Reply only 'done' or the error.")
    argv = [dispatch.claude_bin(), "-p"] + shlex.split(os.environ.get("AIMOST_WAKE_ARGS", "")) + \
        ["--model", model, "--permission-mode", "bypassPermissions"]
    settings = dispatch._role_settings(name)
    if settings:
        argv += ["--settings", settings]
    argv.append(prompt)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(DROP_ENV)}
    env.update(_session_env(name))
    rc = dispatch.wake_run(name, argv, cwd=_wake_dir(), timeout=120, env=env)
    return "ok" if rc == 0 else ("target", f"claude -p exit {rc}")


def _session_env(name: str) -> dict:
    """What a message to the role's live session needs besides this process's environment: the session's own Claude
    Code configuration directory when it is not this process's (a provider folder's own) — the message is addressed
    there; {} for the process's own directory or no session."""
    try:
        from .. import claude_store
        return claude_store.session_env(name)
    except Exception:
        return {}


def nudge(name: str, text: str, *, fallback: bool = False):
    """Tell the live idle session ``name`` to read its inbox: ``ok``, ``("target", why)`` or ``("fault", note)``. The
    courier is the way, the model messenger is the owner's choice (``AIMOST_WAKE_COURIER=model``) and the fallback
    (``fallback=True``, which the dispatcher asks after a ``fault``)."""
    from .. import dispatch
    if fallback:
        dispatch.log(f"wake {name} — the courier is at fault, woken by the model messenger instead")
    if fallback or os.environ.get("AIMOST_WAKE_COURIER") == "model":
        return _model_nudge(name, text)
    return _courier_nudge(name, text)
