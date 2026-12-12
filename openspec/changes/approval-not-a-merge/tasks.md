# Tasks — approval-not-a-merge

## 1. Red test first
- [x] `tests/test_gitlab.py` (Watch.test_an_approval_says_it_is_not_a_merge_order): the approval event carries the line `an approval is not an order to merge`; the removal event does not.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k not_a_merge_order` — fails on the current code.

## 2. The watch
- [x] `watch.poll`: the approval event gets `APPROVAL_NEXT` as its second line.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 3. Documents
- [x] none: the event text is read by sessions, no document quotes it.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
