"""Questions with buttons (spec: questions): the ask spec, how a question post looks, cancelling one.

Pure functions — the posting itself is ``post.Poster.ask``; the edge redraws a pressed question with the same ``render``.

An ask spec — ``{"context": "…", "parts": [{"title", "text", "options": […], "rec": N}], "to": [logins],
"mention": [logins], "discuss": bool, "sink": "<answer-sink key>", "ref": "<id on the sink's side>"}``. ``rec`` is an
option number (1…); an option may be given as ``{"label", "text"}`` or ``"label :: meaning"`` — the part then keeps
``options`` as labels (the edge, the answers and the sinks see labels) and ``explain`` as the meanings, shown one line per
button above the buttons; a part may carry ``actions`` — buttons its answer sink supplied (``sink_actions``), shown instead
of the edge's. Each button's
context carries only what the edge needs to find and verify the question — the spec and answers live in the post's
props (``aimost_ask``, ``aimost_answers``): a context with the whole spec, repeated per button, made big questions exceed
the server's request limit.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from typing import Dict, List, Optional, Tuple

from .textcheck import mentioned
from .names import P

TITLE_MAX = 300
OPTION_MAX = 40   # a button label, in characters after trimming; no override (design D2)
CUSTOM = "✍️ own answer"
DISCUSS = "💬 discuss in DM"
SEND = "📨 Send answers"
SEP = " :: "      # "<label> :: <meaning>" — an option with its meaning on the command line


class AskError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def new_id() -> str:
    return "ask-" + secrets.token_hex(4)


def split_options(part: dict, k: int = 0) -> None:
    """An option is a label with its meaning: ``{"label", "text"}``, ``"<label> :: <meaning>"`` or a plain label. The part
    keeps ``options`` as the labels and, when any option has a meaning, ``explain`` — the meanings in the buttons' order
    ("" for none). Idempotent: a part already split stays as it is."""
    opts = part.get("options")
    if not isinstance(opts, list):
        return
    old = part.get("explain") if isinstance(part.get("explain"), list) else []
    labels, explain = [], []
    for m, o in enumerate(opts, 1):
        if isinstance(o, dict):
            label, text = str(o.get("label") or "").strip(), str(o.get("text") or "").strip()
            if not label:
                raise AskError(f"--ask: option {m}{f' of item {k}' if k else ''} has no \"label\" — "
                               '{"label": "<button>", "text": "<what it means>"}', 4)
        elif isinstance(o, str) and SEP in o:
            label, text = (x.strip() for x in o.split(SEP, 1))
            if not label:
                raise AskError(f"--ask: option {m}{f' of item {k}' if k else ''} has no label before \"{SEP.strip()}\" — "
                               '"<button> :: <what it means>"', 4)
        else:
            label, text = o, str(old[m - 1] if m <= len(old) and old[m - 1] else "")
        labels.append(label)
        explain.append(text)
    part["options"] = labels
    if any(explain):
        part["explain"] = explain
    else:
        part.pop("explain", None)


def meaning(part: dict, m: int) -> str:
    ex = part.get("explain") or []
    return str(ex[m - 1] or "") if 0 < m <= len(ex) else ""


def norm_rec(spec: dict) -> dict:
    """``rec`` to an option number: a number string or the option text are accepted; anything else — refusal (the edge
    compares a number, and a string ``rec`` silently lost its ⭐). Options with their meanings are split first."""
    parts = spec.get("parts") if isinstance(spec.get("parts"), list) else []
    for n, part in enumerate(parts, 1):
        if isinstance(part, dict):
            split_options(part, n if len(parts) > 1 else 0)
    for n, part in enumerate(spec.get("parts") or [], 1):
        r, opts = part.get("rec"), [str(o) for o in part.get("options") or []]
        if r is None or isinstance(r, int) and not isinstance(r, bool) and 1 <= r <= len(opts):
            continue
        if isinstance(r, str) and r.strip().isdigit() and 1 <= int(r) <= len(opts):
            part["rec"] = int(r)
        elif isinstance(r, str) and r in opts:
            part["rec"] = opts.index(r) + 1
        else:
            raise AskError(f"item {n}: rec={r!r} is neither an option number 1…{len(opts)} nor an option's text")
    return spec


def from_args(rest: List[str]) -> dict:
    """``"<question>" "<option>"… [--rec N]`` or ``<spec>.json`` → normalised spec."""
    rest = list(rest)
    rec = None
    if "--rec" in rest:
        i = rest.index("--rec")
        if i + 1 >= len(rest):
            raise AskError("--rec <option number>")
        rec, rest = rest[i + 1], rest[:i] + rest[i + 2:]
    if len(rest) == 1 and rest[0].endswith(".json"):
        try:
            with open(rest[0], encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError) as x:
            raise AskError(f"--ask {rest[0]}: {x}")
    elif len(rest) >= 3:
        part = {"title": rest[0], "text": "", "options": rest[1:]}
        if rec is not None:
            part["rec"] = int(rec) if str(rec).isdigit() else rec
        spec = {"context": "", "parts": [part]}
    else:
        raise AskError("--ask: \"<question>\" and at least two options, or a .json spec")
    return check(norm_rec(spec))


def _check_options(options: list, item: int = 0) -> None:
    """A button is a short label: the details of an option are its meaning, shown next to it (spec: questions)."""
    over = [(n, str(o).strip()) for n, o in enumerate(options, 1) if len(str(o).strip()) > OPTION_MAX]
    if not over:
        return
    n, text = over[0]
    shown = text[:OPTION_MAX] + "…"
    more = f" and {len(over) - 1} more" if len(over) > 1 else ""
    raise AskError(
        f"--ask: option {n}{f' of item {item}' if item else ''} is {len(text)} characters (\"{shown}\"){more}; "
        f"a button label is at most {OPTION_MAX}.\n"
        "The details of an option are its meaning, shown on the card next to its button: the button carries a short "
        "label, the meaning follows it — "
        + MEANING_EXAMPLE, 4)


def looks_like_path(title: str) -> bool:
    """One word that names a file — ``/tmp/q.md``, ``~/x``, ``./x`` or an existing file: an agent meant "read the
    question from there", and the person would see the path as the question."""
    t = title.strip()
    if not t or any(c.isspace() for c in t):
        return False
    return t.startswith(("/", "~/", "./", "../")) or os.path.isfile(os.path.expanduser(t))


BARE_LABEL = re.compile(r"^(?:\d{1,3}|[A-Za-z])[.)]?$")
ITEM = re.compile(r"^\s*(?:\d{1,3}|[A-Za-z])[.)]\s+\S")      # a numbered or lettered list line
MEANING_EXAMPLE = ('aimost post --ask "<the question>" "1 :: <what and why>" "2 :: <…>" --rec 1, or a .json spec '
                   '{"parts": [{"title": "<the question>", "options": [{"label": "1", "text": "<what and why>"}, '
                   '{"label": "2", "text": "<…>"}], "rec": 1}]}')


def _list_line(core: str):
    """A list item of that label: "1. …", "1) …", "1 - …", "1 — …" — the label, then "." or ")" or a dash, then a space.
    Case-sensitive: "A merge is pending" or "1:30 deploy" is prose, not the meaning of a button."""
    return re.compile(r"^\s*%s(?:[.)]|\s+[-—–])\s+(.*)$" % re.escape(core))


def _refuse_meaning(missing: List[str], k: int, why: str) -> None:
    raise AskError(
        f"--ask: the button{'s' if len(missing) > 1 else ''} {', '.join(repr(m) for m in missing)}"
        f"{f' of item {k}' if k else ''} carr{'y' if len(missing) > 1 else 'ies'} no meaning on the card: {why} "
        "Give each button its meaning — on the command line \"1 :: <what and why>\", in a .json spec "
        '{"label": "1", "text": "<what and why>"}; or one numbered line per button, in order and nothing else '
        "numbered: " + MEANING_EXAMPLE, 4)


def lift_numbered(part: dict, spec: dict, k: int, single: bool, strict: bool = True) -> None:
    """A bare label ("1", "2)", "A.") is a reference: its meaning stands on the card (spec: questions). Buttons that carry
    their meaning pass. Bare buttons without it take it from a numbered list — the part's text, or the question's context
    when it has one part — and only when that list is exactly one line per button, consecutive and in the buttons' order,
    with no other line starting with a button's label: the lines leave the text and become the meanings. Anything else is
    refused (a day summary "1. #232 merged" is no meaning of button 1). ``strict=False`` — the edge's own check of a
    request: a list that is not plainly the buttons' is left where it is, drawn as the bridge that asked sent it (a bridge
    older than this rule checked it its own way)."""
    opts = [str(o).strip() for o in part.get("options") or []]
    bare = [m for m, o in enumerate(opts, 1) if BARE_LABEL.match(o) and not meaning(part, m)]
    if not bare:
        return
    if len(bare) < len(opts):
        if not strict:
            return
        _refuse_meaning([opts[m - 1] for m in bare], k, "a card mixing bare buttons with others takes no list.")
    pats = [_list_line(o.rstrip(".)")) for o in opts]
    found = []          # (holder, field, line index, button number, meaning)
    for holder, field in ((part, "text"), (spec, "context") if single else (None, "")):
        if holder is None or not holder.get(field):
            continue
        for i, ln in enumerate(str(holder[field]).split("\n")):
            for m, pat in enumerate(pats, 1):
                got = pat.match(ln)
                if got:
                    found.append((id(holder), field, i, m, got.group(1).strip()))
                    break
            else:
                if ITEM.match(ln):                    # "3. Later" beside buttons 1 and 2: a list that is not theirs
                    found.append((id(holder), field, i, 0, ""))
    ok = (len(found) == len(opts) and len({(h, f) for h, f, _, _, _ in found}) == 1
          and [m for _, _, _, m, _ in found] == list(range(1, len(opts) + 1))
          and [i for _, _, i, _, _ in found] == list(range(found[0][2], found[0][2] + len(opts)))
          and all(x[4] for x in found))
    if not ok:
        if not strict:
            return
        why = ("no line on the card starts with it." if not found else
               f"the card has {len(found)} line(s) starting with a button's label for {len(opts)} button(s) — the list "
               "must be exactly one line per button, consecutive, in order, with a meaning after the label.")
        _refuse_meaning(opts, k, why)
    holder = part if found[0][0] == id(part) else spec
    field = found[0][1]
    lines = str(holder[field]).split("\n")
    drop = {x[2] for x in found}
    holder[field] = "\n".join(ln for i, ln in enumerate(lines) if i not in drop).strip()
    part["explain"] = [x[4] for x in found]


def unfold(part: dict) -> None:
    """A part the bridge folded for an edge older than the meanings (``wire``): the folded lines leave the text again."""
    fold = part.pop("fold", None)
    if isinstance(fold, str) and fold and isinstance(part.get("text"), str) and part["text"].endswith(fold):
        part["text"] = part["text"][:-len(fold)].rstrip()


def wire(spec: dict) -> dict:
    """The spec as the card request carries it: each part with meanings also gets them folded into its ``text`` as
    "<label> — <meaning>" lines, named in ``fold``. An edge older than the meanings draws ``text`` and shows them there;
    a current edge takes the fold out again (``unfold``) and draws them next to the buttons."""
    out = json.loads(json.dumps(spec))
    for part in out.get("parts") or []:
        if not any(part.get("explain") or []):
            continue
        rows = "\n".join(f"{o} — {meaning(part, m)}" if meaning(part, m) else str(o)
                         for m, o in enumerate(part.get("options") or [], 1))
        fold = ("\n\n" if part.get("text") else "") + rows
        part["text"] = (part.get("text") or "") + fold
        part["fold"] = fold
    return out


def check(spec: dict, strict: bool = True) -> dict:
    parts = spec.get("parts")
    if not isinstance(parts, list) or not parts:
        raise AskError("--ask spec: \"parts\" — a non-empty list")
    for k, part in enumerate(parts, 1):
        if not isinstance(part, dict):
            raise AskError(f"--ask: item {k} — an object with a title and options")
        unfold(part)
        split_options(part, k if len(parts) > 1 else 0)
        if len(part.get("options") or []) < 2:
            raise AskError(f"--ask: item {k} needs at least two options")
        _check_options(part["options"], k if len(parts) > 1 else 0)
        t = part.get("title") or ""
        if not t.strip():
            raise AskError(f"--ask: item {k} has no question (title)")
        if looks_like_path(t):
            raise AskError(
                f"--ask: question{f' {k}' if len(parts) > 1 else ''} is a file path ({t.strip()!r}), not a question: "
                "the question text goes into the argument itself, the bridge does not read files there. Context — a "
                "separate post (`aimost post --file x.md`) or the text/context fields of a .json spec.", 4)
        if len(t) > TITLE_MAX or "\n" in t.strip():
            raise AskError(
                f"--ask: question{f' {k}' if len(parts) > 1 else ''} — {len(t)} characters"
                f"{' with line breaks' if chr(10) in t.strip() else ''}: a question is one sentence up to {TITLE_MAX} "
                "characters. Context — a separate post (`aimost post --file x.md`) or the text/context fields of a .json "
                "spec ({\"context\": …, \"parts\": [{\"title\": <question>, \"text\": <explanation>, …}]}).", 4)
        part.setdefault("text", "")
        spec.setdefault("context", "")
        lift_numbered(part, spec, k if len(parts) > 1 else 0, len(parts) == 1, strict)
    spec.setdefault("context", "")
    return spec


def action_url(conn: dict) -> str:
    """Where Mattermost sends a press: the edge as the chat server sees it (``EDGE_PUBLIC``: host:port or a URL)."""
    pub = (conn.get("EDGE_PUBLIC") or "aimost-edge:8767").rstrip("/")
    return (pub if "://" in pub else "http://" + pub) + "/action"


def client_auth(conn: dict) -> dict:
    """Button signature on the bridge side: the owner's key and its id."""
    a = {"secret": conn.get("EDGE_SECRET", "")}
    if conn.get("EDGE_KEY_ID"):
        a["kid"] = conn["EDGE_KEY_ID"]
    return a


def _shown(part: dict, a: dict) -> str:
    return part["options"][a["option"] - 1] if a.get("option") else "«" + (a.get("text") or "") + "»"


def choosing(spec: dict) -> bool:
    """A question of several parts whose buttons are all the edge's: a press is a choice that can change, and "📨 Send
    answers" sends them all at once. A sink's question, or a part with a sink's own buttons, keeps press = answer."""
    parts = spec.get("parts") or []
    return len(parts) > 1 and not spec.get("sink") and not any(p.get("actions") for p in parts)


def legend(part: dict, pick: int = 0) -> str:
    """One line per button, in the buttons' order, right above them: the label in bold, then its meaning."""
    if not any(part.get("explain") or []):
        return ""
    rows = []
    for m, opt in enumerate(part["options"], 1):
        mark = "✅ " if m == pick else "⭐ " if m == part.get("rec") else ""
        mean = meaning(part, m)
        rows.append(f"{mark}**{opt}**" + (f" — {mean}" if mean else ""))
    return "\n".join(rows)


def part_title(part: dict, n: int, total: int) -> str:
    """No bare number before a question — "1." read as option 1. One part: the question alone; several: "Question 2 of 3"."""
    return part["title"] if total == 1 else f"Question {n} of {total}: {part['title']}"


def _with(text: str, more: str, gap: str = "\n\n") -> str:
    return (text + gap if text and more else text) + more


def render(q: str, spec: dict, answers: Dict[str, dict], agent: Optional[str], auth: dict,
           url: str, tag: bool = True, drafts: Optional[Dict[str, dict]] = None) -> Tuple[str, List[dict]]:
    """A question post: (message, attachments). Per item — the chosen answer or the buttons, with the meanings of the
    buttons one line each above them. ``answers`` — ``{"<item>": {option | text, by}}``; ``drafts`` — the choices of a
    question of several parts not sent yet (``choosing``), same shape: the chosen button carries ✅, and "📨 Send answers"
    appears once every part has one; ``auth`` signs the buttons; ``url`` — the edge action URL; ``tag=False`` — the
    addressees' mention line is left to the caller (the edge's first line carries it), the questions stay in the text."""
    atts = []
    parts = spec["parts"]
    drafts = {k: v for k, v in (drafts or {}).items() if k not in answers} if choosing(spec) else {}
    for n, part in enumerate(parts, 1):
        a = answers.get(str(n))
        att = {"title": part_title(part, n, len(parts)), "text": part.get("text") or ""}
        if a:
            mean = meaning(part, a.get("option") or 0)
            att["text"] = _with(att["text"], f"✅ **{_shown(part, a)}**" + (f" — {mean} · @{a['by']}" if mean
                                                                          else f" — @{a['by']}"), "\n")
        elif part.get("actions"):
            att["actions"] = part["actions"]
        else:
            d = drafts.get(str(n)) or {}
            pick = int(d.get("option") or 0)
            att["text"] = _with(att["text"], legend(part, pick))
            if d.get("text"):
                att["text"] = _with(att["text"], f"✅ «{d['text']}»", "\n")
            ctx = {"q": q, "part": n, **auth, "agent": agent}
            mark = lambda m: "✅ " if m == pick else "⭐ " if m == part.get("rec") else ""   # noqa: E731
            att["actions"] = [{"id": f"p{n}o{m}", "name": mark(m) + str(opt),
                               "type": "button", "integration": {"url": url, "context": dict(ctx, option=m)}}
                              for m, opt in enumerate(part["options"], 1)]
            att["actions"].append({"id": f"p{n}custom", "name": ("✅ " if d.get("text") else "") + CUSTOM,
                                   "type": "button", "integration": {"url": url, "context": dict(ctx, custom=True)}})
        atts.append(att)
    done = len(answers) >= len(parts)
    if drafts and not done and len(answers) + len(drafts) >= len(parts):
        ctx = {"kind": "send", "q": q, **auth, "agent": agent}
        atts.append({"text": "", "actions": [{"id": "send", "name": SEND, "type": "button",
                                              "integration": {"url": url, "context": ctx}}]})
    if spec.get("discuss") and not done:
        ctx = {"kind": "discuss", "q": q, **auth, "to": spec.get("to"), "agent": agent}
        atts.append({"text": "", "actions": [{"id": "discuss", "name": DISCUSS, "type": "button",
                                              "integration": {"url": url, "context": ctx}}]})
    context = spec.get("context") or ""
    if done:
        res = [f"{p['title']} → **{_shown(p, answers[str(n)])}** — @{answers[str(n)]['by']}"
               for n, p in enumerate(parts, 1)]
        return "✅ " + (context + "\n" if context else "") + "\n".join(res), atts
    head = "❓ " + context
    if spec.get("mention"):
        # addressees: mentioned in the first line and the question itself in the post body — a mention inside an
        # attachment card notifies nobody; someone already mentioned in the text is not repeated
        said = context + " " + " ".join(p.get("title") or "" for p in parts)
        names = [u for u in spec["mention"] if not mentioned(said, u)]
        titles = [(t if len(t) <= TITLE_MAX else t[:TITLE_MAX - 1] + "…") for t in
                  (" ".join(p["title"].split()) for p in parts)]
        ask = titles[0] if len(titles) == 1 else "\n".join(f"• {t}" for t in titles)
        head = ("".join(" @" + u for u in names)[1:] + "\n" if names and tag else "") + "❓ " + \
            (context + "\n" if context else "") + ask
    if choosing(spec) and not answers:
        chosen = len(drafts)
        return head + (f"\n_Chosen {chosen} of {len(parts)} — a choice can change until {SEND} is pressed._"
                       if chosen < len(parts) else f"\n_All chosen — press {SEND}; a choice can still change._"), atts
    return head + f"\n_Answered {len(answers)} of {len(parts)}._", atts


def preview(spec: dict, extra: Optional[List[str]] = None) -> str:
    """The card as the person will see it, in plain text — what ``aimost post --ask`` prints after the link, so the agent
    sees what it sent: the message, each part (title, text, the meaning lines) and its buttons in brackets; ``extra`` —
    the buttons the edge adds to every question card. A card with meanings ends with a note on how an older edge shows
    them."""
    msg, atts = render("ask-…", spec, {}, None, {}, "")
    out = [msg]
    for att in atts:
        names = [a.get("name") or "" for a in att.get("actions") or []]
        body = [x for x in (att.get("title") or "", att.get("text") or "") if x]
        out.append("\n".join(body + (["  ".join(f"[{x}]" for x in names)] if names else [])))
    if extra:
        out.append("  ".join(f"[{x}]" for x in extra))
    if any(any(p.get("explain") or []) for p in spec.get("parts") or []):
        out.append(OLD_EDGE_NOTE)
    return "\n\n".join(x for x in out if x)


OLD_EDGE_NOTE = ("(an edge older than the meanings shows them as plain lines \"<label> — <meaning>\" at the end of the "
                 "part's text, with the buttons below)")


def sink_actions(got, n: int) -> List[dict]:
    """A sink's buttons for item ``n`` (``buttons(spec, part)``) checked: Mattermost actions, each with a name and an
    ``integration.url``; ids and the type are filled in. Anything else — ``AskError`` (the question is not posted)."""
    if not isinstance(got, list) or not got:
        raise AskError(f"item {n}: the sink's buttons — a non-empty list of actions")
    out = []
    for m, a in enumerate(got, 1):
        i = a.get("integration") if isinstance(a, dict) else None
        if not (isinstance(a.get("name") if i else None, str) and a["name"].strip() and isinstance(i, dict)
                and isinstance(i.get("url"), str) and i["url"].strip()
                and isinstance(i.get("context", {}), dict)):
            raise AskError(f"item {n}, button {m}: an action needs a name and integration.url")
        out.append({"id": f"p{n}s{m}", "type": "button", "name": a["name"],
                    "integration": {"url": i["url"], "context": dict(i.get("context") or {})}})
    return out


def title(spec: dict) -> str:
    """One line for the registry and lists: the first item's question (+N more)."""
    parts = spec.get("parts") or [{}]
    t = " ".join((parts[0].get("title") or spec.get("context") or "").split())[:120]
    return t + (f" (+{len(parts) - 1})" if len(parts) > 1 else "")


def cancelled_patch(post: dict, why: str, by: Optional[str] = None, at: Optional[int] = None) -> dict:
    """Patch body that cancels a question in place: buttons removed (items and given answers stay), the message starts
    with "⏹ Question cancelled: <why>", props get ``aimost_cancelled``. A patch replaces props whole — all are copied."""
    at = int(time.time() * 1000) if at is None else at
    props = dict(post.get("props") or {})
    props["attachments"] = [{k: v for k, v in a.items() if k != "actions"} for a in props.get("attachments") or []]
    props[P("cancelled")] = {"why": why, "at": at, **({"by": by} if by else {})}
    return {"message": f"⏹ Question cancelled: {why}\n" + (post.get("message") or ""), "props": props}


def answered_patch(post: dict, where: str, answer: str, by: Optional[str] = None, at: Optional[int] = None) -> dict:
    """Patch body for a question answered outside chat (``where``: terminal | panel): buttons removed (items and given
    answers stay), the message starts with "✅ Ответ дан в терминале: <answer>" (panel: "в панели"), props get
    ``aimost_answered`` = {where, answer, by, at}. A patch replaces props whole — all are copied."""
    if where not in ("terminal", "panel"):
        raise ValueError(f"where {where!r}: terminal or panel")
    if not answer:
        raise ValueError("an answered patch takes the answer")
    at = int(time.time() * 1000) if at is None else at
    props = dict(post.get("props") or {})
    props["attachments"] = [{k: v for k, v in a.items() if k != "actions"} for a in props.get("attachments") or []]
    place = "панели" if where == "panel" else "терминале"
    props[P("answered")] = {"where": where, "answer": answer, "at": at, **({"by": by} if by else {})}
    return {"message": f"✅ Ответ дан в {place}: {answer}\n" + (post.get("message") or ""), "props": props}
