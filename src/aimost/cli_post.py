"""``aimost post`` — post as the role's bot (specs: text, questions).

  aimost post [--via <conn>] [--channel <name>|dm|dm:<login>] [--thread <root_id>|--new-thread] [--file <path>]…
             [--attach] [--invite] [--plain] [--kind status|mr|report|discussion] [--why "<reason>"]
             [--expire <30m|36h|1d>] ["<text>"|-]
      --kind names the post's kind (props ``<prefix>_post_kind``; none is discussion): the channel's rule for that kind
      (`/post expire rule`) decides when the edge's pass deletes it; --expire is the post's own term (props
      ``<prefix>_expires_at``, ms), stronger than a rule. Both for a plain post only — not --ask, --pin, --edit
  aimost post [--via …] [--channel …|--thread …] --ask "<question>" "<option>"… [--rec N]
      an option is "<label> :: <meaning>" (or a bare label): the label, at most 40 characters, is the button, and the card
      shows one line per button above them — the label in bold, then its meaning (markdown); --rec N marks one with ⭐.
      Several questions: a press is a choice that can change, "📨 Send answers" sends them all as one answer event.
      Output adds the card as the person sees it. No --file: the card carries no text, so the command refuses — the
      long text is a post of its own first, then the short question
  aimost post [--via …] [--channel …|--thread …] --ask <spec>.json
      {"context": "…", "parts": [{"title": "<question>", "text": "…", "options": [{"label": "✅ Merge", "text": "<what it
      does>"}, "⏳ Wait"], "rec": 1}]}; bare numbered buttons "1" "2" take their meanings from a numbered list only when it
      is exactly one line per button, consecutive and in order
      [--to <login>[,<login>…]] [--ttl <hours>] [--blocking] — flags may come before or after --ask
      [--sink <key> [--ref <id>]] — the owner's answer goes to a plugin's answer sink (``aimost plugins``), with the
      id of the question on its side
  aimost post [--via …] --channel <name> --pin <key> "<text>"|--file <doc>.md
  aimost post [--via …] --edit <post_id> "<new text>"
  aimost post [--via …] --cancel <ask-id|confirmation id|post_id> "<why>"
      a question is cancelled; the role's own confirmation card is closed ("⏹ cancelled: <why>"), and after ✅ the
      confirmation is withdrawn (AIMOST_CONFIRM=<id> stops passing, the card gets "⏹ withdrawn: <why>") unless the
      action already ran (code 2); a declined, closed or unknown confirmation — code 2, another role's card — code 3
  aimost post [--via …] --conclude <DM thread root> "<outcome>"
  aimost post --open-asks

Reason (--why "<one line, at most 300 characters>"): a post into an open or private channel names why when it starts a
thread, or when the role has no dialog in the thread it goes into (no one wrote to it there and it never posted there);
without it the command exits 2 and posts nothing. Not needed in a direct or group message, in the running turn's thread,
for --edit, --cancel, --conclude and --pin. The reason is kept in the dialog database (`aimost dialog`), not added to the
post: `aimost post --channel team --new-thread --why "the owner asked for a deploy window" "…"`.

Text: ``-`` reads it from standard input (``aimost post … - <<'EOF'``); a ``.md`` file without text is sent as the post's text (long — in parts into the thread), as an attachment only
with ``--attach``. Another file without text is refused (code 2): it would go as an attachment with an empty post —
name a single document ``.md``, pass the text via ``-``, or add ``--attach`` for an attachment with no text on purpose.
Two or more questions as text are refused (code 4) — ask with buttons; a quote or a log — ``--plain``.
A wall of text is refused (code 11): the first line over 200 characters, a paragraph or a line over 350, or over 500 without
a field, a list or a heading — the point first, fields in bold each on its own line, lists as lists (``--plain``, a ``.md``
document and a pin are not checked).
A question in a channel needs ``--to`` (code 2); buttons are accepted only from the addressees, who must be people:
a bot in ``--to`` is refused (code 6) — a question to a bot or a role goes to its thread, mention the bot in a post
or ``aimost inbox put <role>``.
Unknown logins — code 6, mentioned people not in the channel — code 7 (``--invite`` adds them), the bot not in the
channel — code 8. Not admitted, no bot, someone else's post — code 3.
Output: the post's id and its link (``<URL>/<TEAM>/pl/<id>``) — hand the link on to whoever has to find the post.
Role: ``AIMOST_ROLE`` or the Claude Code session's name. Connection: ``--via`` from the inbox event, else the role's own.
"""

from __future__ import annotations

import os
import re
import sys
import urllib.error
from typing import List

from . import dialogs, plugins, post, questions

VALUED = ("--via", "--channel", "--thread", "--file", "--edit", "--to", "--pin", "--cancel", "--ttl", "--conclude", "--sink",
          "--ref", "--expire", "--kind", "--why")
KINDS = ("status", "mr", "report", "discussion")


def duration_ms(v: str):
    """``30m``, ``36h``, ``1d`` → ms; None — not a duration above zero (the edge reads a rule the same way)."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mhd])", (v or "").strip().lower())
    if not m or not float(m.group(1)) > 0:
        return None
    return int(float(m.group(1)) * {"m": 60_000, "h": 3_600_000, "d": 86_400_000}[m.group(2)])


FLAGS = ("--plain", "--new-thread", "--attach", "--invite", "--open-asks", "--blocking")


def parse(argv: List[str]):
    """Flags anywhere: before the text, and after ``--ask`` (its tail are options and ``--rec``)."""
    opts: dict = {}
    files: List[str] = []
    flags = set()

    def take(a: List[str]):
        if a[0] in VALUED and len(a) >= 2:
            if a[0] == "--file":
                files.append(a[1])
            else:
                opts[a[0][2:]] = a[1]
            return a[2:]
        if a[0] in FLAGS:
            flags.add(a[0][2:])
            return a[1:]
        return None

    a = list(argv)
    while a[:1]:
        rest = take(a)
        if rest is None:
            break
        a = rest
    if a[:1] == ["--ask"]:
        tail, i = [a[0]], 1
        while i < len(a):
            rest = take(a[i:])
            if rest is None:
                tail.append(a[i])
                i += 1
            else:
                i = len(a) - len(rest)
        a = tail
    return opts, files, flags, a


def main(argv: List[str]) -> int:
    if any(x in ("-h", "--help") for x in argv):
        print(__doc__)
        return 0
    opts, files, flags, a = parse(argv)

    def die(msg: str, code: int = 2) -> int:
        print("aimost post: " + msg, file=sys.stderr)
        return code

    try:
        is_ask = a[:1] == ["--ask"]
        spec = questions.from_args(a[1:]) if is_ask else None
        if opts.get("edit") and (is_ask or files or len(a) != 1):
            return die('--edit <post_id> "<new text>" — text only: buttons and files are not edited')
        if "cancel" in opts and (len(a) != 1 or files or is_ask):
            return die('--cancel <ask-id|confirmation id|post_id> "<why>" — the reason is required, no buttons or files')
        if "conclude" in opts and (len(a) != 1 or files or is_ask):
            return die('--conclude <DM thread root> "<outcome>" — the outcome in one line')
        if is_ask and files:
            return die("--file with --ask: a question card carries no text or files, so the file would be lost — "
                       "post it as a separate post first (`aimost post --file x.md`), then the short --ask")
        if is_ask and (opts.get("pin") or flags & {"attach", "plain"}):
            return die("--pin / --attach / --plain — not with --ask: a question card is buttons only; "
                       "post the text separately")
        if opts.get("pin") and "attach" in flags:
            return die("--pin with --attach: a pin is one text post, nothing is attached to it")
        if opts.get("pin") and files and not (post.document(files) and not a):
            return die("--pin with --file: a pin is one text post — either \"<text>\" or one .md file as its text, "
                       "no attachments (they would be lost)")
        if "open-asks" in flags and (a or files):
            return die("--open-asks — no text or files")
        if "blocking" in flags and not is_ask:
            return die("--blocking — only with --ask: a question without whose answer the work stands")
        if ("sink" in opts or "ref" in opts) and not is_ask:
            return die("--sink / --ref — only with --ask")
        if "ref" in opts and "sink" not in opts:
            return die("--ref <id> — only with --sink <key>: the id belongs to the sink's side")
        why = opts.get("why")
        if why is not None and (not why.strip() or "\n" in why or "\r" in why or len(why) > dialogs.WHY_MAX):
            return die(f"--why: one line of at most {dialogs.WHY_MAX} characters — why this thread is opened "
                       "or why you write into it")
        ttl = None
        if "ttl" in opts:
            if not is_ask:
                return die("--ttl <hours> — only with --ask")
            try:
                ttl = float(opts["ttl"])
            except ValueError:
                ttl = -1.0
            if not ttl > 0:
                return die(f"--ttl {opts['ttl']!r}: hours, a number above zero")
        expire = None
        if "expire" in opts:
            if is_ask or opts.get("edit") or opts.get("pin") or "cancel" in opts or "conclude" in opts:
                return die("--expire — only for a plain post (not --ask, --pin, --edit, --cancel, --conclude)")
            expire = duration_ms(opts["expire"])
            if expire is None:
                return die(f"--expire {opts['expire']!r}: a duration like 30m, 36h, 1d")
        if "kind" in opts:
            if is_ask or opts.get("edit") or opts.get("pin") or "cancel" in opts or "conclude" in opts:
                return die("--kind — only for a plain post (not --ask, --pin, --edit, --cancel, --conclude)")
            if opts["kind"] not in KINDS:
                return die(f"--kind {opts['kind']!r}: one of {', '.join(KINDS)}")
        if not is_ask and len(a) > 1:
            return die("one text argument (quote it); see --help")
        if not is_ask and a == ["-"]:
            a = [sys.stdin.read()]
            if not a[0].strip():
                return die("-: the text from standard input is empty — nothing posted")
        if files and not (a and a[0].strip()) and "attach" not in flags and not post.document(files) \
                and all(os.path.isfile(f) for f in files):
            return die("--file without text: " + ", ".join(files) + " would go as an attachment with an empty post"
                       " — name a single document `.md` to send it as the post's text, pass the text via `-` (stdin),"
                       " or add `--attach` to post the attachment with no text on purpose")
        role = post.role_name()
        if not role:
            return die("no role name (not in a Claude Code session and no AIMOST_ROLE)")
        if "open-asks" in flags:
            out = post.open_asks(role)
        else:
            via = opts.get("via")
            if not via and opts.get("cancel", "").startswith("ask-"):     # cancel where it was asked
                from . import askstore
                via = (askstore.asks(role).get(opts["cancel"]) or {}).get("via")
            if not via and "cancel" in opts:                               # a confirmation: where it was asked
                from . import confirm
                via = (confirm.pending_record(role, opts["cancel"]) or {}).get("via")
            p = post.Poster(role, via)
            p.keep_dialogs, p.why = True, (why or "").strip()
            where = dict(channel=opts.get("channel", "dm"), thread=opts.get("thread", ""),
                         new_thread="new-thread" in flags)
            if "cancel" in opts:
                out = p.cancel(opts["cancel"], a[0])
            elif "conclude" in opts:
                out = p.conclude(opts["conclude"], a[0])
            elif opts.get("edit"):
                out = p.edit(opts["edit"], a[0], plain="plain" in flags)
            elif is_ask:
                if opts.get("sink") and plugins.sink(p.conn, opts["sink"]) is None:
                    return die(f"--sink {opts['sink']!r}: no such answer sink on connection {p.conn['NAME']} "
                               "(`aimost plugins`)")
                out = p.ask(spec, to=opts.get("to", ""), invite="invite" in flags, ttl=ttl,
                            blocking="blocking" in flags, sink=opts.get("sink", ""), ref=opts.get("ref", ""), **where)
            else:
                text = a[0] if a else ""
                if files and not text.strip():
                    text = ""
                out = p.send(text, files=files, attach="attach" in flags, invite="invite" in flags,
                             plain="plain" in flags, pin=opts.get("pin", ""), expire_ms=expire, kind=opts.get("kind", ""),
                             **where)
    except (post.PostError, questions.AskError) as e:
        return die(str(e), e.code)
    except urllib.error.HTTPError as e:
        return die(f"chat server: HTTP {e.code} {e.reason}", 1)
    except urllib.error.URLError as e:
        return die(f"chat server unreachable: {e.reason}", 1)
    for line in out:
        print(line)
    return 0
