# peer-guard-grant — design

## D1. Where the grant is asked

`peer_guard` in `src/aimost/hooks.py` holds a peer turn read-only.
For a shell command (the tool's `WRITE_TOOLS` entry is `shell`) it now:

1. refuses a command matching `confirm-deny` (`confirm.match(cmd, confirm.patterns("deny"))`), naming the pattern and its hint when the user's `confirm-deny` file gives one, as `confirm_guard` does — with no `aimost confirm` hint: a confirmation can never cover such a command;
2. computes `read_only_reason(cmd, cwd)`;
3. when the read-only list refuses the command, asks each function of `confirm.GRANTS` with `(role, command, hook_input)`: the first reason lets the command through, an exception counts as no reason;
4. then the existing `AIMOST_CONFIRM=<id>` path — a valid confirmation is spent and passes (unchanged: a read-only command that carries the prefix is checked here too);
5. else refuses with the read-only reason when there is one, and passes.

Why this order: `confirm_guard` checks `confirm-deny` before the grants, and the same order must hold in a peer turn — otherwise a grant would lift the never-allowed list in one kind of turn and not in another.
The grants are asked only when the read-only list refuses the command, so a reading command in a peer turn calls no plugin: a grant may go to the network to ask its plugin.
The confirmation prefix stays a path after the grants, as in `confirm_guard`; a command that is both granted and confirmed passes by the grant and spends no confirmation.

## D2. The deny list in a peer turn

`peer_guard` did not check `confirm-deny` before: a deny-pattern command was refused only because it was a write, and a valid `AIMOST_CONFIRM=<id>` prefix could pass it.
A command matching `confirm-deny` now does not pass in a peer turn at all; the refusal names the pattern and `confirm-deny` instead of the read-only reason, and carries the pattern's hint when the user's `confirm-deny` file gives one.
It offers no `aimost confirm` hint: `aimost confirm` refuses a deny-pattern command in its `commands` (exit code 4), so the only way is the *[owner](../../../docs/glossary.md#owner)*'s word in the session itself.

## D3. What a grant is not

A grant is a plugin's answer for one command: it passes no file-writing tool call (the file branch of `peer_guard` never asks `confirm.GRANTS`), no other command of the turn, and no role other than the one the hook found — the functions receive that role and decide themselves.
No new state and no ledger: the functions live in the plugins, the core only calls the list.
The first user is a run of `ai-playbooks`: its plugin registers a grant over `GET /plugins/ai-playbooks/api/v1/runs/<run>/mandate?role=&command=`, which reads the approver's consent from the *[edge](../../../docs/glossary.md#edge)*'s attested press record; a timeout or an unparsed answer is `None` (fail closed).

## D4. Tests

`tests/test_hooks.py` (PeerGuard): a grant lets its command pass in a peer turn while other commands and a file write stay refused, and a read-only command asks nobody; a grant does not lift `confirm-deny`, alone or under a confirmation; a grant that raises is no grant and the next one is still asked.
`tests/test_hooks.py` (ConfirmGuard.test_grant_plugin) keeps the confirmation guard's own grant test.
