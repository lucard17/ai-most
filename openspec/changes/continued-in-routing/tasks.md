# Tasks — continued-in-routing

## 1. Red tests first

- [x] `tests/test_adapters.py` (ContinuedIn): a live row continued in a live session is marked `superseded_in` and `live()` reads the current session; a target that is not live leaves the row unmarked; `find` follows the chain when both are closed and through a longer chain, keeps the found session on a cycle or a broken link; the last record in the tail decides, a record outside the tail is not read, the tail is read again after the transcript grows.
- [x] `tests/test_dispatch.py` (ContinuedIn): a superseded live row is not ambiguous and the current session is nudged; a closed role resumes the latest session of the chain; a continuation that is not live keeps two live sessions ambiguous as before.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_adapters.py" -k ContinuedIn` and the same for `test_dispatch.py` — red on the old code.

## 2. The tail reader, the adapter and the dispatcher

- [x] `src/aimost/claude_store.py`: `CONTINUED_TAIL` (64 KiB), `continued_in(path)` reading only the tail and caching by path, size and modification time; `forget()` drops the cache too.
- [x] `src/aimost/adapters/claude.py`: `_mark_superseded` marks live rows whose `continued-in` target is live; `agents()` applies it to copies of the snapshot; `sessions()` carries `superseded_in` on the row; `live()` reads the current row; `find()` follows the chain with cycle and broken-link fallback.
- [x] `src/aimost/dispatch.py` (`live` drops `superseded_in` rows) and `src/aimost/adapters/__init__.py` (`sessions_of` drops `superseded_in` rows).
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_adapters.py"` and `-p "test_dispatch.py"` — green.

## 3. Documents

- [x] `docs/adapters.md`: the `sessions()` interface row names `superseded_in`; the `claude` rows for stores read, `find`, `live` and `sessions()` describe the tail read, the mark and the chain.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` and `-p "test_adapters.py" -k BundledDocs` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates after the documents.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.
