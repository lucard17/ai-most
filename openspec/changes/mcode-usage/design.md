# Design: `mcode-usage`

## Decisions

### D1. Where the numbers live

`mcode` 0.8.8 writes a session's messages to `<dataDir>/v2/sessions/<YYYY>/<MM>/<DD>/<HH-MM-SS-mmm>-session_<base64url(session_id)>/messages.jsonl`, where `dataDir` is `~/.minimax`.
The directory name ends in the URL-safe base64 of the session id without padding, so the file of a session is found from the `session_id` a hook carries without reading other sessions.
An assistant message line holds `message_id`, `turn_id` and `message`: `model` and `usage` with `input`, `output`, `cacheRead`, `cacheWrite`, `totalTokens`, `cost`.
`input` counts the prompt tokens not served from the cache (`input + output + cacheRead + cacheWrite` equals `totalTokens` on the live records of 19 December 2026).

The block `mcode` of the ai-most-agents usage database is not touched: it reads Claude Code transcripts only, and the *[bridge](../../../docs/glossary.md#bridge)* keeps its own file.

### D2. The Stop hook records, not the wake

A turn ends with a Stop hook in the terminal window and in a wake through `mcode exec` alike; the input carries `session_id`, `turn_id` and `cwd`, and no transcript path.
The Stop path of the inbox hook already finds the role by the directory, so the recorder is called there, before the inbox greedily decides and before the empty-inbox early return: a turn that read nothing still spent tokens.
The recorder is a function of the `mcode` *[adapter](../../../docs/glossary.md#adapter)*; a harness without it records nothing.
It runs inside the 10-second hook budget: one open, one seek, one read of the appended bytes and one append.

### D3. An incremental read with a visible state

The offset of each session stays in `<state>/mcode-usage-offsets.json` (`{session: {path, offset}}`), written under the same file lock as the append to `<state>/mcode-usage.jsonl`.
A file shorter than its saved offset was rewritten and is read again from the start; a line without a closing newline is left for the next read; a message whose `message_id` is already in the usage file is not written again, so a reread of a rewritten file counts each message once.
A missing file, a session without usage records, an unreadable directory: nothing is written, nothing is printed, no exception leaves the hook.
The usage file is append-only; a truncated last line is skipped by the report.

### D4. One line per assistant message

`{"at": <unix s>, "role": "ops", "model": "DeepSeek-Flash", "session": "mvs_…", "turn": "turn_…", "message": "msg-…", "fresh": 14795, "cached": 5248, "cache_write": 0, "out": 424}`

`at` is the message's own timestamp in seconds where it is a number, else the hook's time.
The names `fresh`, `cached`, `out` are those of the prototype's file, so that a report reads the old prototype lines the same way; lines without a role or with non-numeric counts are skipped.
A turn can hold several assistant messages (tool loops); the report counts a turn once by its `turn` id and sums the three token fields `fresh`, `cached` and `out`; `cache_write` stays in the line.

### D5. The two commands

`aimost mcode-usage report [--role R] [--days N] [--json]`: the usage file, filtered by role and by an age of at most N days; the table shows per role and model: turns, fresh, cached, out.
No file — an empty table and exit 0. `aimost mcode-usage quota [--json]`: `GET <AIMOST_MINIMAX_QUOTA_URL or https://api.minimax.io/v1/token_plan/remains>` with `Authorization: Bearer <MINIMAX_SUB_KEY>`.
The key comes from `AIMOST_MINIMAX_KEY_FILE` (default `~/.config/minimax/key.env`), the first `MINIMAX_SUB_KEY=` line.
The text line per model is the prototype's: the name, the 5-hour remainder and its reset, the week remainder and its reset; `--json` prints `model_remains` as it came.
No key file, no key, a failed request or an answer without `model_remains`: one line on stderr, exit 1. The key never goes to stdout, stderr or an error message.

### D6. What does not change

- `aimost setup --mcode` keeps its hooks and skills; the recorder rides on the existing Stop handler and needs no new event.
- The prototypes in `.work/` stay out of the repository; the regular commands take their names.
- No new glossary term: "usage file" is plain wording.

## Open questions for the owner

None that block the code.
The display of these numbers in the panel belongs to `ai-most-agents`; the shared file path and line shape are said in `docs/mcode.md`.
