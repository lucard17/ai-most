# Tasks — claude-config-dirs

## 1. Every config directory is read (red first)

- [x] Write the failing tests first: `tests/test_adapters.py` (`ProviderDirs`: a session in a provider's config directory is found without `CLAUDE_CONFIG_DIR`; `claude agents --json` is asked of every directory with its own `CLAUDE_CONFIG_DIR` and merged; a directory that does not answer gives no list; a closed role there is resumed with its own `CLAUDE_CONFIG_DIR`; a role in the main directory needs no override).
- [x] `src/aimost/claude_store.py`: `main_root`, `providers_root`, `roots`, `transcript_of` (the newest copy across roots), `root_of_transcript`, `session_config_dir`, `session_env`; the title index and the role map over every root (a file per root, lookups over all); `live_cwd`; `agents_list` per root with its own `CLAUDE_CONFIG_DIR`, merged, `None` when a query did not answer.
- [x] `src/aimost/dispatch.py`: `launch_env` adds `claude_store.session_env(name)` for the `claude` adapter; `src/aimost/adapters/claude.py`: the courier and the model messenger run with the session's own config directory when it is not the dispatcher's.
- [x] `tests/helpers.py`: isolate `AIMOST_CLAUDE_CONFIG_DIRS`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k ProviderDirs -k test_title_index -k test_adapters -v` — the check must catch: a session of a provider directory invisible to `transcript_of`, `title`, `newest_titled`, `live_cwd`, `find` and `live`; a single `claude agents --json` query; a resume or a courier without the session's config directory.

## 2. Documents

- [x] `docs/adapters.md`: the `claude` adapter's "Stores read", `live`, launch and `nudge` rows say every configuration directory in use is read and the session's own directory is used for a launch or a message.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k "OpenspecShape or Glossary or ProseLines" -v`

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
