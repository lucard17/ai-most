# Design — wait-guard

## Context

A session that ends its turn waiting for the *[owner](../../../docs/glossary.md#owner)* without a question *[card](../../../docs/glossary.md#card)* waits for an answer nobody was asked for.
On 29.12 the *owner* found a role waiting for hours after asking in prose in a thread; the rule "a question is a *card*" was in the canon but nothing held it.
The *[bridge](../../../docs/glossary.md#bridge)* already owns the question registry (`asks/<role>.jsonl`), the confirmation marks (`<marks>/<role>/<id>.json`) and the Stop hooks of Claude Code (`aimost-hook inbox`).

## Decisions

### D1. The check is a Stop hook of the ai-most plugin
All harnesses the *bridge* serves load the plugin's hooks, and one place owns the registry of questions; a guard in the *owner*'s other tooling would read the same files through a second door.
The Stop hook sees the last message and can block the stop once with a reason — the same mechanism the stale-questions *[reminder](../../../docs/glossary.md#reminder)* uses.

### D2. What is read as "waiting for the owner"
Only the last assistant text of the turn (the transcript tail; else the hook input's `last_assistant_message`), without quoted text, inline code or fences.
A phrase counts when it is a first-person wait about an answer, word, decision, confirmation, choice or approval, or waiting until the *owner* answers, and it names the *owner* or nobody; a named other actor (`от ai-plan`, `from ai-plan`) or the inbox is not the *owner*.
A heuristic cannot be perfect: it stays narrow (first person only, quoted text skipped), and a false block costs one continuation, because the guard blocks once per turn.

### D3. What is a card
An open ask record of the role with a post whose addressees include the *owner* of its connection, or a confirmation mark of the role that is unused, unwithdrawn, within its life and has a *card*.
A *card* addressed to somebody else is not a question to the *owner*; an answered or cancelled question is not open.
A `--local` question without a *card* is not a *card*.

### D4. Once per turn
`<marks>/<role>.wait-asked` holds the turn's first record id; the next Stop of the same turn passes, a new turn is judged again.
Without a transcript turn id the harness flag `stop_hook_active` stands in: the guard does not block a stop it has just blocked.

### D5. Silent where another hook speaks or there is nothing to judge
No *bridge* directory, no role, a subagent, empty text, or unread inbox events at that Stop (the inbox hook blocks that stop and hands them): the guard passes.
A failure of the guard passes too — a guard that raises must not hold a turn.

## Risks

- A phrase the patterns miss stays silent; the guard is a *reminder*, not a proof.
- A sentence about waiting for the *owner* inside a longer report is blocked once if it is first-person — accepted for the same reason.
- Codex, mcode and OpenCode hook inputs carry no last-message text and no transcript tail the guard reads: they pass silently until an *[adapter](../../../docs/glossary.md#adapter)* names one.
