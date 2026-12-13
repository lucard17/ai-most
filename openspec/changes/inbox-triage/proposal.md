# Sort the inbox before a wake: `inbox-triage` (prototype)

## In plain words

Today every new inbox event wakes an idle or closed session: fifteen GitLab approvals and peer notes overnight are up to fifteen wakes, each one a model turn.
With triage switched on for a role, the dispatcher first asks the triage plugin about the new events: wake now, wake later together with others (a batch), or not at all.
The *[owner](../../../docs/glossary.md#owner)* switches it on and off in one step and tunes every decision with settings: per channel, per role, globally.
Where a rule says "classify", Jev from TypeSafe AI answers typed questions about the event with numbers ("urgent: 0.95"), never with text.

Example, one night of the role `backend`, twenty-four synthetic events, a live run with Jev on 13.12 (`tools/triage-demo`):

- 23:05–03:30 — GitLab approvals and notes, a lint failure, green nightly builds, a peer's report, people's talk and questions: batched.
- "good morning" and "lol" in `random` (rule `skip`): no wake; they stay in the inbox and are read with the next wake.
- 04:00 "nightly build 814 FAILED: prod is down" — Jev's urgency 0.95: the session wakes at once and reads the thirteen held events with it.
- A person's direct message, a mention of the role, the *owner*'s direct message, a *[reminder](../../../docs/glossary.md#reminder)*: wake at once, never sent to Jev.
- Six wakes for twenty-four events (preset `threshold` with `urgent_at=0.5`, `question_for_me=threshold`, a 6-hour batch and a digest at 08:00).

## Why

A wake costs a model turn and breaks the session's context for events that need nothing from it.
The session cannot tell routine from fire before it wakes; something cheap has to look first.

## What changes

- **The hook.** The *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* asks the wake gates (a new plugin extension point `wake_gate`) about a role's events since its last *[wake](../../../docs/glossary.md#wake)*, in chat and auto mode only.
  A gate answers `now`, `hold` (a batch: asked again next pass), `drop` (handled for waking; the events stay unread) or nothing.
  Any `now` wins; a gate that fails abstains; a gate never wakes by itself and never changes an event.
- **The plugin.** `triage` is a built-in plugin; it does nothing until a role is switched on.
- **What an event is.** Fixed: the *owner*'s direct message and a *reminder* always wake and are never sent.
  A person's direct message, a mention of the role (the link now writes why it routed a post into the event, `routed`), a person's question in a classified channel, other talk of people — each has its own setting.
  Everything else follows the channel's rule.
- **Channel rules.** `aimost inbox triage rule <key> <wake|batch|classify|skip|off>`; a key is a channel name, `local` (a message from a session on this machine), `kind:<kind>` (a plugin source such as `kind:gitlab`) or `*` (the default, `off`).
- **Settings.** `aimost inbox triage set <name> <value> [--role R | --channel C]`, `unset`, `show [--role R] [--channel C]`; a channel's value wins over the role's, the role's over the global one.
- **Failure.** No key, a timeout, an HTTP error or a malformed answer: the event wakes as without triage.
- **Record.** Each decision goes to the *[decision log](../../../docs/glossary.md#decision-log)* as code `triage`: the rule and the numbers, never the text.

## Settings

All live in `<config>/triage.json` (0600), read on every pass.

| Setting | Default | What it decides |
| ---- | ---- | ---- |
| `source` | `threshold` | Who decides a classified event: `threshold` (Jev's urgency against `urgent_at`), `jev` (Jev's own wake choice), `both` (now if either says now). |
| `urgent_at` | 0.4 | Urgency at or above it wakes now. |
| `ignore_below` | 0.05 | Urgency below it is chatter: no wake (`off` — never). |
| `owner_at` | off | Needs-the-owner's-word at or above it wakes now; asks one more question. |
| `min_conf` | 0.5 | Source `jev`: a wake choice less sure than this wakes now. |
| `person_dm` | wake | A person's direct message: wake, batch, classify or skip. |
| `mention` | wake | A mention of the role: the same choices. |
| `question` | classify | A person's question in a classified channel: Jev is asked whom it is for and how urgent. |
| `question_for_me` | wake | A question Jev says is for this role: wake, or let the urgency decide (`threshold`). |
| `talk` | batch | Other talk of people in a classified channel. |
| `batch_window_s` | 3600 | A batch wakes when its oldest event is this old. |
| `batch_max` | 15 | A batch wakes when it holds this many events. |
| `digest_at` | none | A batch also wakes at these times of day, e.g. `08:00,14:00` — whichever comes first. |
| `questions_file` | built-in | The questions sent to Jev, JSON; `aimost inbox triage questions` prints the default to start from. |
| `max_chars` | 2000 | The event's text is cut to this before it is sent. |
| `timeout_s` | 8 | Jev's answer is waited for this long; then the event wakes. |
| `model` | `jev-latest` | The Jev model route. |

## On and off

- **One step.** `aimost inbox triage on backend` / `off backend`; `on` / `off` alone is the global switch (on unless turned off, so one role's `on` is enough).
  The command prints the state the next pass will see in one line, e.g. `triage backend: on — global on; roles on: backend; source threshold, urgent_at 0.4, batch 3600 s/15; from the next pass`.
- **No restart.** The file is read on every pass.
- **Off is the old behaviour at once.** A held batch exists only as "events since the last wake"; with the gate silent, the next pass wakes for them.
  Events triage marked "no wake" are not woken by the switch: they are read with the next wake, as before.
- **From the chat (sketch).** `/agent triage <role> [on|off]` beside `/agent mode`: a command the *[edge](../../../docs/glossary.md#edge)* lists and the *[bridge](../../../docs/glossary.md#bridge)* answers.
  Plugins can register an *edge* command but not a *bridge* answer yet; it needs one more registrar method and an *edge* release.
  In the terminal the same through the session-mode hook (`/session-mode triage on|off`) — also a sketch.

## Privacy

Under the `classify` rule (and the `classify` value of the people's settings) the event's text (cut to `max_chars`), its kind, channel, sender, the sender's role and the role's name leave the machine for `api.typesafe.ai`.
TypeSafe's legal page says it does not train on user data; retention is set by its Data Processing Agreement, zero retention only for enterprise customers on request.
Nothing is sent unless the *owner* names a channel `classify`; `aimost inbox triage rules` marks each such line "the text goes to Jev".
The key is `TYPESAFE_API_KEY` or `<config>/typesafe-key`, owner-only (a looser file is refused).

## Live results (13.12, Jev, the same 24 synthetic events)

Jev was asked about 13 of the 24 events; the other 11 were decided by rules without sending.

| Preset | Wakes | Woke now | Tokens in / out |
| ---- | ---- | ---- | ---- |
| `threshold` | 13 | 11: lint failure (urgency 0.40), three people's questions, prod down ×2, person DM, mention, *owner* DM, unit-test failure (0.42), *reminder* | 5172 / 422 |
| `jev` | 14 | 12: as above plus a review nit (Jev chose "now") | 6290 / 659 |
| `both` | 14 | 12: the same as `jev` | 6771 / 867 |
| `threshold` + `urgent_at=0.5`, `question_for_me=threshold`, batch 6 h, digest 08:00 | 6 | 6: prod down ×2, person DM, mention, *owner* DM, *reminder* | 5172 / 422 |

What the numbers say:

- Jev's urgency separates well: prod down 0.95, failed pipelines 0.37–0.45, approvals and green builds 0.06–0.12.
- Jev's own wake choice says "now" for routine notes; `jev` and `both` save less than `threshold`.
- "Whom is this question for" answered `backend` for questions addressed to `frontend` and `deployer`: with the default wording it is not reliable — a first case for `questions_file`.
- The same event scored 0.37 and 0.40 in two runs: a threshold right at a typical value flips.

## Cost

One request per classified event, about 400–520 input tokens with one or two questions (the live run: 5172 in for 13 events).
The price is not on the public docs; it is in TypeSafe's console.
Asked once per event: the decision is kept per inbox line (`<inbox>/<role>.triage.json`).

## Open questions for the owner

1. The defaults: keep `urgent_at` 0.4, or 0.5 as in the best run?
   And `question_for_me` — `wake` (a question that may be for the role wakes it) or `threshold`?
2. The batch: a window, digest times, both (as built)?
   Which digest times by default, if any?
3. Channel rules are one set for every role; settings can be per role.
   Should rules be per role too?
4. "For another role" and "needs the *owner*'s word": only in the *decision log*, or a line the session sees with the event?
5. Should a peer session's message (`local`) ever be sent out, or is `local` a fixed wake like the *owner*'s direct message?
6. The chat switch `/agent triage`: build it now (*bridge*, *edge* release) or later?

## Out of scope

- A live session that is busy: its hook delivers events in the turn as before; triage only decides the dispatcher's wakes.
- CLI mode: unchanged; triage is not asked there.

## Impact

- Affected specs: none yet (prototype; deltas for `delivery` and `extensions` after the *owner*'s word).
- Affected code: `src/aimost/dispatch.py` (`WAKE_GATES`, `_gate_verdict`, `_one`), `src/aimost/plugins.py` (`wake_gate`, `BUILTIN`), `src/aimost/cli_inbox.py` (`triage` hand-over), `src/aimost/link.py` (`routed` in the event), new `src/aimost_triage/`.
- Tests: `tests/test_triage.py`; demo `tools/triage-demo`.
- Documents: to be named after the *owner*'s word.
- Deployment: the *bridge* only; the chat switch would need an *edge* release.
