# Harness hardening: `harness-hardening`

## Why

An audit of the bundled `codex` and `mcode` harnesses found gaps after the previous fix batch.
The documented `pip install` path cannot set up hooks: the wheel carries no `bin/aimost-hook` and no skills for mcode, and `codex_setup.code_root()` points at a root that has no hook entry.
The mcode hooks setup moved a stale *[bridge](../../../docs/glossary.md#bridge)* block past the *[owner](../../../docs/glossary.md#owner)*'s groups, reused one backup name within a second, rewrote its *[shim](../../../docs/glossary.md#shim)* on a current run, and its check skipped a missing *shim*, a missing login-shell `aimost` and an entry without `--relaunch on`.
The Codex check read a failing `codex features list` as features turned off and missed a bare `[hooks]` table without a TOML reader.
The mcode guard facts also lacked direct tests like Codex's.

## What changes

- The wheel carries the executable `bin/aimost-hook`, `mcode-skills/inbox/SKILL.md`, `mcode-skills/session-mode/SKILL.md` and `skills/remind/SKILL.md` inside the installed `aimost` package.
  `MANIFEST.in` puts the same assets in the source distribution, so a wheel built from it keeps them, and a build with a missing asset fails loudly instead of writing an empty wheel.
  `codex_setup.code_root()` answers the repository root of a checkout when it has the hook entry, otherwise the installed package directory; `mcode_setup.code_root()` follows it.
- `aimost setup --codex` and `aimost setup --mcode` work from an unpacked wheel, while a checkout resolves as before.
  The installed hook entry finds the package from a foreign directory without `PYTHONPATH`, and the login-shell fix names a real console script or launcher instead of the wheel's absent `bin/aimost`.
- An empty or whitespace-only mcode hooks file is read as an empty object.
  A stale *bridge* block is rewritten at its own positions with surplus *bridge* groups dropped and *owner* groups kept, and a backup name gets a numeric suffix on collision.
- A current `aimost setup --mcode` run writes neither the *shim* nor `code-root`.
  The mcode check fails a missing or non-executable *shim*, a `code-root` without an absolute directory holding an executable `bin/aimost-hook`, and an `aimost` missing from the login shell.
  It warns without failing about a *[wake registry](../../../docs/glossary.md#wake-registry)* entry of mcode without `--relaunch on`, naming the complete `aimost wake add` command that keeps the entry, and resolves an absent `relaunch` with `AIMOST_DEFAULT_RELAUNCH`.
- Direct tests cover the bundled mcode guard facts: import, `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin` on marks and `refuse`.
  The existing bundled import ceiling already loops over every bundled *[adapter](../../../docs/glossary.md#adapter)*, `mcode` included.
- A failing `codex features list` query is read as cannot tell, never as `features.hooks` off.
  The TOML-free inline-hook check detects a bare `[hooks]` table.
  A test pins the dispatcher's nudge text against `codex.nudge`'s matching pattern.

## Impact

- Affected specs: `delivery` (two requirements modified, two added).
- Affected code: `setup.py`, `src/aimost/codex_setup.py`, `src/aimost/mcode_setup.py`.
- Affected tests: `tests/test_packaging.py`, `tests/test_mcode_setup.py`, `tests/test_adapters.py`, `tests/test_codex_setup.py`, `tests/test_setup.py`.
- Documents: none in this change — `docs/adapters.md`, `docs/codex.md`, `docs/mcode.md`, `README.md` and the canon `delivery` spec sync are owned by a separate owner-approved stage.
- Packaging: adds `setup.py` build command; the wheel now carries the hook entry and the *bridge*'s skills.
