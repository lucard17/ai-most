# Tasks — guard-seam

Builds on main at be14839. The Codex turn label and `apply_patch` parser stay the tasks of `codex-integration` (#101); group 3 here moves them into the adapter if they land first.

## 1. The interface and the claude facts, behaviour unchanged (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (GuardSeam: a listed writing tool of a stand-in harness is guarded, an unlisted tool is refused in a peer turn and passes otherwise, unreadable paths are refused, a shadowing adapter is not asked, a raising `turn_origin` is `unknown`, the refusal form comes from the adapter's `refuse`, the origin answer holds the guard without the mark, `unknown` falls back on the marks) and `tests/test_adapters.py` (GuardFacts: the bundled `claude` names `WRITE_TOOLS`, `turn_origin` and `refuse`, with today's four tools).
- [ ] `src/aimost/adapters/claude.py`: `WRITE_TOOLS`, `turn_origin` (calls the transcript reader of `turn_origin.py`), `refuse` (the `deny` JSON); light imports only.
- [ ] `src/aimost/hooks.py`: one function that reads the facts of the harness from its bundled module (as `_harness_words` reads `LIFECYCLE`), and `peer_guard`, `confirm_guard` and `deny` using it; the `Bash`/`Edit`/`Write`/`NotebookEdit` literal and the `turn_id` test leave the guards.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_hooks` — the check must catch: a tool name left as a literal in `peer_guard`, an unlisted tool let through in a peer turn, a shadowing adapter file imported by a hook, a refusal built outside the adapter, and any change of `PeerGuard` or `ConfirmGuard` results for Claude Code.

## 2. The codex facts (red first)

- [ ] Write the failing tests first: `tests/test_adapters.py` (GuardFacts: the bundled `codex` names `refuse` as exit code 2 with the reason on stderr and `WRITE_TOOLS` with `Bash`; its `turn_origin` answers `unknown`) and `tests/test_hooks.py` (GuardSeam: an `apply_patch` call in a peer Codex turn is refused as an unlisted tool, in an owner turn it passes).
- [ ] `src/aimost/adapters/codex.py`: the three facts, as in the tests.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_adapters -k test_hooks` — the check must catch: a Codex refusal that is not exit code 2, and a Codex peer turn in which `apply_patch` passes.

## 3. Order with `codex-integration`

- [ ] If #101 is merged first: move its turn label reader into the codex adapter's `turn_origin` and its patch parser into `WRITE_TOOLS["apply_patch"]`, its tests unchanged; if this is first, leave a line in #101's proposal Impact naming the two places.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k CodexTurnSource -k CodexPeerGuard` — the check must catch: a label reader or a patch parser left in `hooks.py`.

## 4. The setup check names the unguarded (red first)

- [ ] Write the failing tests first: `tests/test_setup.py` (GuardCheck: an adapter in the wake registry with none of the three facts is named with what it leaves unguarded; the bundled adapters print nothing; a missing `refuse` or `turn_origin` has its own line; no "guarded" line without `WRITE_TOOLS`).
- [ ] `src/aimost/firstrun.py`: the lines, per bundled adapter and per adapter the wake registry names.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_setup` — the check must catch: silence about a harness without `WRITE_TOOLS`, a line that calls it guarded, and a line for a bundled adapter that names its facts.

## 5. Documentation

- [ ] `docs/adapters.md`: three rows in the interface table (`WRITE_TOOLS`, `turn_origin`, `refuse`, all optional, read from the bundled module without calling it); in "The bundled adapters, exactly" one row per fact for each bundled adapter, with `WRITE_TOOLS` added to the constants the section must name.
- [ ] `tests/test_adapters.py`: add `WRITE_TOOLS` to the constants tuple of `BundledDocs.test_the_constants_outside_the_interface_are_named_in_the_section`, and keep `test_the_documented_methods_equal_the_code` green (the three facts are not among its `METHODS`).
- [ ] `docs/harnesses.md`: a decision next to "The harness names its lifecycle commands", and the "Deny a tool call" and "Hook at the start of a turn" rows pointing at it.
- [ ] Run `python3 -I bin/reformat-prose --check openspec docs README.md`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k BundledDocs -k test_glossary -k test_openspec_shape -k test_prose_lines` — the check must catch: a guard fact the section does not name, a broken glossary link, a requirement without its test line, and prose that is not one sentence per line.
