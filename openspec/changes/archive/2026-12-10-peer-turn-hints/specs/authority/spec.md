## ADDED Requirements

### Requirement: A refusal of the peer guard names what was refused and what passes
When the peer guard refuses a shell command in a peer-started turn, the reason SHALL name the command of the chain that is not on the read-only list.
The reason SHALL also say that the other commands of the chain that only read — a reply in the thread with `aimost post` among them — pass when they are run as a command of their own.
The rest of the reason stays: the *[peer mark](../../../../../docs/glossary.md#peer-mark)*'s senders and the way to an action through a confirmation.

#### Scenario: a reply chained with a command that is not read-only
- **WHEN** in a peer turn the session runs `aimost post --thread t "answer"; mytool sync`
- **THEN** refused; the reason names `mytool` and says that `aimost post` passes on its own, and the same `aimost post` run alone goes through
Test: NEW — `tests/test_hooks.py` (PeerGuard.test_a_refused_chain_names_the_command_and_the_reply_that_passes)
