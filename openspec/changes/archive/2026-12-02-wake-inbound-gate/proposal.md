# The dispatcher names the receiver's inbound gate when a message wake does not land

## Why

An idle session is woken with an inter-session message. Claude Code can hold such a message for human review: when the
receiving session gates inbound cross-session messages (`crossSessionInbound`, which is the default when the session's
permission mode class differs from the sender's — the dispatcher's wake helper runs under `bypassPermissions`), the
message is neither delivered nor refused — it waits for a person. The dispatcher does the right thing (the cursor check
logs "NOT read … the wake did not land") but stays silent on the cause, and the operator debugs the transport instead of
a one-line setting. Observed on this machine on 01.12.2026: message wakes to two role sessions reported "did not land"
in every verify window while the pings sat on someone's review panel.

## What changes

- `dispatch.verify`: when a **message** wake did not land, the log line names the first suspect — the receiver's inbound
  message review (`crossSessionInbound`) — and how to clear it (the receiver accepts inbound messages, or runs in the
  sender's permission mode class). Resume/command wakes keep the bare line: there is no inbound message to hold there.
- README, setup step 3: role sessions must not gate inbound messages, one sentence with the setting name.

## Out of scope

Changing the review gate itself (a Claude Code setting, the owner's call); retrying a held wake (the log policy is
unchanged — a launched wake is never retried by itself); detecting the gate before sending (the receiver's settings are
not readable from the dispatcher).
