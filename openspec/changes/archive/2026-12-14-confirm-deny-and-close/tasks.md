# Tasks — confirm-deny-and-close

## 1. Red tests first
- [x] `tests/test_confirm.py` (Deny): a denied entry of `commands` is refused with exit code 4 before any server call, naming the entry, the pattern and its hint; a free comment is no hint; a blank line between a hint and its pattern drops the hint; a step in words is not matched.
- [x] `tests/test_hooks.py` (ConfirmGuard): the refusal of a denied command names the hint, and is unchanged for a pattern without one.
- [x] `tests/test_post.py` (CancelConfirm): a confirmation id and a post id close the role's own card; a confirmed one is withdrawn (mark withdrawn, card closed, guard refuses), also with the edge down (exit 3, mark withdrawn); a spent one is refused as already run; a partly run one is withdrawn for the rest, naming the ran commands; a declined (told by the bridge earlier), a closed one, another role's one and an unknown id are refused with their codes; the close is the record's outcome.
- [x] `tests/test_confirm.py` (EdgeCard): the default wait closes the card as expired at the end of its life; with the edge down there the record stays with no outcome and the message names the bridge; a short wait leaves it open; a closed card ends the wait with exit code 2.
- [x] `tests/test_confirm.py` (Record): the record is written at the post; a told press (✅ or ❌) settles it instead of removing it; a settled record is not read again; a record of an older release is read as one whose wait ended.
- [x] `tests/test_link.py` (EdgeCards): the bridge closes an expired pending confirmation once, does not close a pressed one, and tries again after the edge did not answer.
- [x] `tests/test_confirm.py` (SpendChecksTheServer): a mark whose card carries `aimost_closed` is not attested.
- [x] `tests/test_edge.py` (EdgeCards): a close writes `aimost_closed`; a cancel of a ✅ card adds "⏹ withdrawn"; a press on a closed card gets the closed text and no record; a second close changes nothing.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k Deny -k CancelConfirm -k EdgeCard -k Record -k ConfirmGuard` — the new tests fail on main.

## 2. The deny check
- [x] `confirm.py`: the deny file read with its hints (pattern → hint, one line, at most 300 characters); `match` unchanged for callers that need no hint.
- [x] `cli_confirm.py` / `confirm.request`: each entry of `commands` matched before anything is posted; exit code 4 with the entry, the pattern and the hint.
- [x] `hooks.py`: the guard's deny refusal adds "Hint: <text>" when the pattern has one.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k Deny -k ConfirmGuard` — green.

## 3. Closing a confirmation card
- [x] `confirm.py`: the record — written at the post with the end of the wait; `aimost confirm` and `late_presses` settle it with the answer and who pressed instead of removing it; the readers skip a settled record and one whose wait has not ended.
- [x] `edgecards.py`: the close of a confirmation writes `aimost_closed`; a cancel of a ✅ card keeps its outcome line and adds "⏹ withdrawn: <why>"; `_press_confirm` refuses a press on a closed card; a second close is a no-op.
- [x] `post.py`, `cli_post.py`: `--cancel` takes an eight-hex-digit confirmation id (through the record, `--via` from it) or a confirmation card's post id; after ✅ the mark withdrawn before the edge is asked, a spent mark refused, a partly run one withdrawn for the rest; the refusals name the answer or the close; the close written into the record.
- [x] `confirm.py`: `spend` refuses a withdrawn mark; `verify` refuses a mark whose card carries `aimost_closed`.
- [x] `confirm.py`: at the end of the wait, a wait that reached the end of the life closes the card as expired and writes the close into the record; with the edge not answering, the record stays with no outcome and the message says the bridge closes the card later; a closed card seen in the thread ends the wait with exit code 2.
- [x] `confirm.py`, `link.py`: on the bridge's pass, a pending confirmation of the connection past its life — presses read first, then `close` as expired, then the close written into the record; the edge down leaves the record with no outcome for the next pass.
- [x] `cli_confirm.py` and `cli_post.py`: the help names the close at the end of the life and `--cancel <confirmation id|post id>`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green; the check must catch a card left open after its life, and a press taken on a closed card.

## 4. Documents
- [x] `docs/authority.md`, section 4: the deny check of `aimost confirm`, the `# hint:` line with an example, `--cancel` of a confirmation, the close at the end of the life.
- [x] `SECURITY.md`: nothing to change unless it describes the deny file's format; checked.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
