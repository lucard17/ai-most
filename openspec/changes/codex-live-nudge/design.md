# codex-live-nudge — design

## D1. Liveness from the thread writer lock and the rollout tail

Codex 0.174 marks the session a process writes with the lock file `$CODEX_HOME/thread-writer-locks/<session>.lock`, held with an `flock` while an open terminal, the desktop app, its `codex app-server` daemon or a running `codex exec resume` writes the session; the file is removed when the last writer lets go.
`live(name)` probes that lock with a non-blocking shared flock (`oslock`, as `mcode` probes its worker lock), opening the file without creating it and read-only outside Windows (whose byte lock needs a writable descriptor): a free or absent lock is `none` (closed); a held one is a live session; a file that cannot be opened or a probe that fails for another reason is no answer (`None`), not a closed session.
While the lock is held, the tail of the session's rollout (`$CODEX_HOME/sessions/…/rollout-*<session>.jsonl`) gives the turn state from the last `event_msg` among `task_started` (`busy`), `task_complete` and `turn_aborted` (`idle`); a missing rollout or one without a task event is no answer (`None`), and the dispatcher leaves the role alone for the pass.
Measured on 19 December 2026 (CLI 0.174.0, daemon 0.179.0, Linux): the lock is held while the TUI is open and while `codex exec resume` runs its turn; after the TUI closes the daemon keeps the lock for 52 s, then removes it.
The `held` note stays for the race where the lock is taken between the probe and the dispatcher's resume.

## D2. Nudge through `codex queue`

`nudge(name, text)` runs `codex queue --thread <session> --message <wake prompt>`: the open session (or the daemon holding it) runs the prompt as its next turn, the *[bridge](../../../docs/glossary.md#bridge)*'s `UserPromptSubmit` hook labels the turn `wake`, and the session reads its inbox and answers in the thread.
The prompt is `dispatch.wake_prompt(name, n)` — the same text `wake` sends — because the dispatcher's nudge line names `/inbox`, a Claude Code command Codex has no skill for; the count is read from the dispatcher's line.
`ok` when `codex queue` exits 0; `target` when the role has no session in the *adapter* map or Codex answers `no rollout found for thread id`; `fault` when the binary is missing or the command fails otherwise.
`fallback` is accepted: `fallback=True` (the dispatcher's second ask after a `fault`) runs nothing and answers `fault`, as the queue is the only way.
Measured: with the writer lock held, `codex queue` made the open TUI run the prompt as a turn at once; in the 52 s after close the daemon ran it; with no lock the message stays in Codex's `queue_1.sqlite` and is delivered at the next open of the session — which is why the *[adapter](../../../docs/glossary.md#adapter)* nudges only when the lock probe says the session is live.

## D3. `WAKE_DETACHED` and the relaunch policy

A resume of a Codex session is a whole turn: the *adapter* declares `WAKE_DETACHED = True`, so the dispatcher starts `codex exec resume` detached and judges it by the *[inbox cursor](../../../docs/glossary.md#inbox-cursor)* (as before, and as `mcode`), while `live` still tells an open session.
With `live` present the registry's `relaunch` applies: a closed session is resumed only with `relaunch = "on"`; an entry without it (`warn`) gets the *[owner](../../../docs/glossary.md#owner)* the start hint and no resume.
`hint` names `--relaunch on`, and the docs say so.

## D4. Tests

`tests/test_adapters.py` (CodexAdapter): `live` is `none` without a map entry or a held lock (a stale lock file is free), `idle` and `busy` from the lock and the rollout tail, `None` when the lock is held and the rollout cannot tell; `nudge` queues the wake prompt (`codex queue --thread <id> --message`), and maps the answers to `ok`, `target` and `fault`.
`tests/test_dispatch.py` (CodexWake): a live idle session is nudged through its queue and not resumed; a live busy session gets nothing; the dispatcher's `wake-sent` / `wake … — message` record and cursor verdict are the generic nudge path.
