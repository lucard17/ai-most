# Sort the inbox before a wake: `inbox-triage` (prototype)

## In plain words

Today every new inbox event wakes an idle or closed session: fifteen GitLab approvals and peer notes overnight are up to fifteen wakes, each one a model turn.
With triage switched on for a role, the dispatcher first asks the triage plugin about the new events: wake now, wake later together with others (a batch), or not at all.
The *[owner](../../../docs/glossary.md#owner)* sets a rule per channel: always wake, always batch, batch unless urgent, ask the classifier, never wake, or leave the channel alone.
The classifier is Jev from TypeSafe AI — a model that answers typed questions with numbers ("urgent: 0.97", "wake: batch"), never with text.

Example, one night of the role `backend`, twenty synthetic events (`tools/triage-demo`, stub classifier, a 6-hour batch window):

- 23:05–03:30 — GitLab approvals, review notes, a lint failure, two green nightly builds, a peer's report, two questions for other roles: batched.
- Chit-chat — "thanks" in `dev-team`, "good morning" and "lol" in `random`: no wake; they are still in the inbox and read with the next wake.
- 04:00 "nightly build 814 FAILED: prod is down" in `builds` (rule: batch unless urgent): urgent, the session wakes at once — and takes the thirteen batched events with it.
- 08:00 the *owner*'s direct message: wakes at once, and it is never sent to Jev — whatever the rules say.
- Five wakes for twenty events; with the default one-hour window, nine.

## Why

A wake costs a model turn and breaks the session's context for events that need nothing from it.
The session cannot tell routine from fire before it wakes; something cheap has to look first.

## What changes

- **The hook.** The *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* asks the wake gates (a new plugin extension point `wake_gate`) about a role's events since its last *[wake](../../../docs/glossary.md#wake)*, in chat and auto mode only.
  A gate answers `now`, `hold` (a batch: asked again next pass), `drop` (handled for waking; the events stay unread) or nothing.
  Any `now` wins; a gate that fails abstains; a gate never wakes by itself and never changes an event.
- **The plugin.** `triage` is a built-in optional plugin, off until listed in the connection's `PLUGINS`; it is the only gate for now.
- **Switches.** A global switch and a per-role switch in `<config>/triage.json` (0600), all off by default.
- **Channel rules.** Edited with `aimost inbox triage rule <key> <wake|batch|batch-unless-urgent|classify|skip|off>`, shown with `aimost inbox triage rules`.
  A key is a channel name, `local` (a message from a session on this machine), `kind:<kind>` (a plugin source such as `kind:gitlab`) or `*` (the default, `off`).
- **Fixed.** The *owner*'s direct message and a *[reminder](../../../docs/glossary.md#reminder)* always wake and are never sent out.
- **The batch.** It wakes once its oldest event is `AIMOST_TRIAGE_BATCH_S` old (3600 s) or it holds `AIMOST_TRIAGE_BATCH_N` events (15); an event that wakes takes the batch with it.
- **Jev's questions** per event: urgent (0–1), wake now / batch / none, urgency (score), needs the *owner*'s word (0–1), for which role, answers an open question of the session (0–1).
  An unsure answer (confidence under `AIMOST_TRIAGE_MIN_CONF`) wakes.
  "For another role" is a suggestion in the decision, never a forward.
- **Failure.** No key, a timeout (`AIMOST_TRIAGE_TIMEOUT_S`, 8 s), an HTTP error or a malformed answer: the event wakes as without triage.
- **Record.** Each decision goes to the *[decision log](../../../docs/glossary.md#decision-log)* as code `triage`: the rule and the numbers, never the text.

## Privacy

Under the `classify` and `batch-unless-urgent` rules the event's text (cut to `AIMOST_TRIAGE_MAX_CHARS`, 2000), its channel, sender and the role's name leave the machine for `api.typesafe.ai`.
TypeSafe's legal page says it does not train on user data; retention is set by its Data Processing Agreement, zero retention only for enterprise customers on request.
Nothing is sent unless the *owner* names a channel with one of these two rules; `aimost inbox triage rules` marks each such line "the text goes to Jev".
The key is `TYPESAFE_API_KEY` or `<config>/typesafe-key`, owner-only (a looser file is refused).

## Cost

One request per event under a sending rule, about 400–500 input tokens with six questions (TypeSafe's own example: 428 in, 73 out).
The price is not on the public docs; it is in TypeSafe's console.
Asked once per event: the decision is kept per inbox line (`<inbox>/<role>.triage.json`).

## Open questions for the owner

1. A mode beside cli/chat/auto, or a switch on top of chat and auto (as built)?
   Triage only means something where the dispatcher wakes, so the prototype makes it a switch.
2. The batch: a fixed window (3600 s now), a digest time ("08:00 and 14:00"), or until the role's working hours open?
3. Channel rules: one set for every role (as built), or per role as well?
4. "For another role" and "needs the *owner*'s word": only a note in the *decision log*, or a line the session sees with the event?
5. Should a peer session's message (`local`) ever be sent out, or is `local` a fixed wake like the *owner*'s direct message?
6. The open questions the session asked: Jev gets an empty list now; read them from the question store?

## Out of scope

- A live session that is busy: its hook delivers events in the turn as before; triage only decides the dispatcher's wakes.
- CLI mode: unchanged; triage is not asked there.

## Impact

- Affected specs: none yet (prototype; deltas for `delivery` and `extensions` after the *owner*'s word).
- Affected code: `src/aimost/dispatch.py` (`WAKE_GATES`, `_gate_verdict`, `_one`), `src/aimost/plugins.py` (`wake_gate`, `OPTIONAL`), `src/aimost/cli_inbox.py` (`triage` hand-over), new `src/aimost_triage/`.
- Tests: `tests/test_triage.py`; demo `tools/triage-demo`.
- Documents: to be named after the *owner*'s word.
- Deployment: the *[bridge](../../../docs/glossary.md#bridge)* only; no *[edge](../../../docs/glossary.md#edge)* change.
