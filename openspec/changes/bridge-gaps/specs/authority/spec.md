## ADDED Requirements

### Requirement: A reaction on the confirmation post is the same press
While `aimost confirm` waits for its confirmation, a ✅ (`white_check_mark`) reaction on the confirmation post SHALL count exactly as a press of ✅ Confirm, and a ❌ (`x`) reaction exactly as a press of ❌ Cancel: the same record, the same 15 minutes, spent by its first use, the same merge rule.
A reaction SHALL count only when it is on the confirmation post itself, by a person whose press the button would count (requirement "Who confirms", and the `--to` list when one was given), made after the post and before the confirmation's deadline.
Of the presses and the counting reactions the earliest SHALL decide; a later one MUST NOT change the outcome, and a press of the button after a counted reaction MUST be refused as already answered.
No other gesture MUST confirm: another emoji (`+1`, `heavy_check_mark` included), a reaction on any other post, a reaction by anyone the button would not count, a reaction after the confirmation expired, and any text.
On a counted reaction the post SHALL show what it shows after a press — the text the presser saw, the outcome, who, and "(by reaction)" — with no buttons left. Test: `tests/test_confirm.py` (Reaction), `tests/test_edge.py` (test_confirm_press_after_reaction_is_refused) — NEW

#### Scenario: the owner confirms from a phone
- **WHEN** a chat-started turn ran `aimost confirm` for a deploy, and the owner puts ✅ on the confirmation post within 15 minutes
- **THEN** `aimost confirm` prints the confirmation id as after a press, the post reads "✅ confirmed — @owner (by reaction)" with no buttons, and the deploy command with `AIMOST_CONFIRM=<id>` goes through once
Test: `tests/test_confirm.py` (Reaction.test_owner_check_mark_confirms) — NEW

#### Scenario: ❌ declines
- **WHEN** the owner puts ❌ on the confirmation post
- **THEN** `aimost confirm` exits 1 "❌ declined" and no record is written
Test: `tests/test_confirm.py` (Reaction.test_cross_declines) — NEW

#### Scenario: nothing weaker confirms
- **WHEN** the owner puts 👍 on the confirmation post, or ✅ on the thread's root, or a person outside the role's confirmers puts ✅ on the confirmation post, or the owner puts ✅ after the post read "⌛ expired"
- **THEN** no record is written, the post keeps its buttons (or its expiry), and the guarded command is refused as without a confirmation
Test: `tests/test_confirm.py` (Reaction.test_nothing_weaker_confirms) — NEW

#### Scenario: a press after the reaction
- **WHEN** the owner confirmed by ✅, and a stale client of a confirmer presses ❌ Cancel on the same post
- **THEN** the edge answers that the confirmation is already answered, and the record stays confirmed
Test: `tests/test_edge.py` (test_confirm_press_after_reaction_is_refused) — NEW

## MODIFIED Requirements

### Requirement: Dangerous actions in a chat-started turn need a button
In a turn started by the owner's chat message, a command matching `confirm-patterns` MUST go through only with the prefix of a fresh (at most 15 minutes old) unused confirmation; a command matching `confirm-deny` MUST NOT go through at all.
A confirmation SHALL be spent by its first use.
A confirmation is given only by a press of its button or by the reaction that counts as the same press (requirement "A reaction on the confirmation post is the same press").

A dangerous action on chat text alone without a button, and reuse of a confirmation, MUST NOT go through; for Codex the refusal is exit code 2.

#### Scenario: a deploy from chat
- **WHEN** the turn came from chat, and the session calls a deploy without `AIMOST_CONFIRM`
- **THEN** refused; with a confirmation — goes through once
Test: `tests/test_hooks.py` (ConfirmGuard), `tests/test_confirm.py` (Records)

#### Scenario: "yes" in words is not a confirmation
- **WHEN** the turn came from chat, and the owner answers the confirmation's thread with "yes, go" instead of pressing or putting ✅
- **THEN** `aimost confirm` keeps waiting, and the deploy without a confirmation is refused
Test: `tests/test_confirm.py` (Reaction.test_text_is_not_a_press) — NEW
