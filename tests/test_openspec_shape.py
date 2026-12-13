"""OpenSpec shape (openspec/config.yaml, rules): an active change is a titled proposal with Why / What changes /
Impact, tasks grouped with a check command, and every requirement (canon or delta) names the tests that keep it.
The rule exists because a 02.12 external change landed in its author's own format and the review did not catch it —
what is not checked is not a rule. The canon is held at its current list: a new unkept requirement fails, the
port-era ones below are backfilled as their area is touched, never grown.
The archive is exempt (frozen at close-out), like in test_glossary.py."""
import os
import re
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CHANGES = os.path.join(ROOT, "openspec", "changes")
SPECS = os.path.join(ROOT, "openspec", "specs")

# frozen: canon requirements without a Test:/Oracle: line (port era). Remove entries as they are backfilled.
CANON_UNKEPT = {
    ("openspec/specs/admin/spec.md", "Retiring a bot revokes its tokens first"),
    ("openspec/specs/commands/spec.md", "Authority is checked by the core, not by the command"),
    ("openspec/specs/delivery/spec.md", "Working hours of a role"),
    ("openspec/specs/delivery/spec.md", "Outbound connections only"),
    ("openspec/specs/delivery/spec.md", "A dead role token skips the role, not the connection"),
    ("openspec/specs/delivery/spec.md", "A series of refused tokens alerts over a live connection"),
    ("openspec/specs/edge/spec.md", "The bridge notices a stale edge"),
    ("openspec/specs/edge/spec.md", "The edge watches bridge heartbeats"),
    ("openspec/specs/status/spec.md", "A role served by a service"),
    ("openspec/specs/status/spec.md", "Hours are visible in the bot's status"),
    ("openspec/specs/status/spec.md", "Offline is visible to everyone"),
    ("openspec/specs/status/spec.md", "The owner retires a role's bot"),
    ("openspec/specs/status/spec.md", "A retire names the owner's own copies"),
}

REQUIREMENT = re.compile(r"^### Requirement: (.+)$", re.M)

# A requirement reads in short paragraphs (l17 09.12: a requirement rendered as one wall of text is unreadable).
# Lines are sentences (bin/reformat-prose); a paragraph is a run of non-blank lines that are not list items.
PARA_MAX_SENTENCES = 4
SENTENCE_MAX_CHARS = 350   # link targets not counted
LINK_TARGET = re.compile(r"\]\([^)]*\)")
# frozen: open changes written before the rule; remove an entry when its change is reworked or archived.
WALLS_FROZEN = {"admin-requests-by-role-bots", "session-address", "telegram-personal-mentions"}


def walls(text: str) -> list:
    """(line number, reason) for each over-long paragraph or sentence in the requirement bodies of a delta."""
    found, body, para = [], False, 0
    for n, line in enumerate(text.split("\n"), 1):
        if line.startswith("### Requirement:"):
            body, para = True, 0
            continue
        if line.startswith("#"):
            body = False
            continue
        s = line.strip()
        if not body or not s or s.startswith(("Test:", "Oracle:")):
            para = 0
            continue
        if s.startswith(("- ", "* ")) or re.match(r"\d+\. ", s):
            para = 0
        else:
            para += 1
        if para == PARA_MAX_SENTENCES + 1:
            found.append((n, f"a paragraph of more than {PARA_MAX_SENTENCES} sentences — split it, or make a list"))
        if len(LINK_TARGET.sub("]", s)) > SENTENCE_MAX_CHARS:
            found.append((n, f"a sentence over {SENTENCE_MAX_CHARS} characters — split it, or make a list"))
    return found
KEPT = re.compile(r"^(?:Test:|Oracle:)", re.M)


def _active_changes():
    if not os.path.isdir(CHANGES):
        return
    for name in sorted(os.listdir(CHANGES)):
        path = os.path.join(CHANGES, name)
        if name != "archive" and os.path.isdir(path):
            yield name, path


DOCS_GROUP = re.compile(r"^## \d+\.[^\n]*\b(?:documents?|docs)\b", re.I | re.M)
DOCS_FROM = "2026-12-08"   # archives closed from this day carry a finished Documents group; older ones are frozen as they are


def documents_group(tasks: str) -> str:
    """The text of the tasks group about the documents ("## N. Documents", "## N. The stand, docs and …"); "" — none."""
    m = DOCS_GROUP.search(tasks)
    if not m:
        return ""
    rest = tasks[m.start():]
    nxt = re.search(r"^## ", rest[3:], re.M)
    return rest[:nxt.start() + 3] if nxt else rest


def _spec_files(path):
    for dirpath, _, filenames in os.walk(path):
        for fn in filenames:
            if fn == "spec.md":
                yield os.path.join(dirpath, fn)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class OpenspecShape(unittest.TestCase):
    def test_proposal_sections(self):
        """Every active proposal.md: a title, then ## Why, ## What changes, ## Impact."""
        for name, path in _active_changes():
            proposal = os.path.join(path, "proposal.md")
            self.assertTrue(os.path.isfile(proposal), f"{name}: no proposal.md")
            text = _read(proposal)
            self.assertTrue(text.startswith("# "), f"{name}: proposal.md must open with a title")
            for section in ("## Why", "## What changes", "## Impact"):
                self.assertIn(section, text, f"{name}: proposal.md lacks {section}")

    def test_tasks_groups_name_a_check(self):
        """Every tasks.md group (## N.) names its Verify: check command."""
        for name, path in _active_changes():
            tasks = os.path.join(path, "tasks.md")
            self.assertTrue(os.path.isfile(tasks), f"{name}: no tasks.md")
            text = _read(tasks)
            self.assertTrue(text.startswith("# Tasks"), f"{name}: tasks.md must open with '# Tasks — …'")
            groups = re.split(r"^## ", text, flags=re.M)[1:]
            self.assertTrue(groups, f"{name}: tasks.md has no groups")
            for group in groups:
                title = group.splitlines()[0]
                self.assertIn("Verify:", group, f"{name}: group «{title}» names no Verify: command")

    def test_a_change_names_its_documents(self):
        """A design's lasting knowledge reaches docs/ only through a task: every active tasks.md has a Documents group
        with at least one item — a document to update, or "none: <why>"."""
        for name, path in _active_changes():
            group = documents_group(_read(os.path.join(path, "tasks.md")))
            self.assertTrue(group, f"{name}: tasks.md has no Documents group (## N. Documents) — name the docs/ files the "
                                   "change updates, or one item \"none: <why>\"")
            self.assertRegex(group, r"(?m)^- \[[ x]\] ", f"{name}: the Documents group lists no item")

    def test_an_archived_change_finished_its_documents(self):
        """An archive closed from DOCS_FROM on has every item of its Documents group ticked."""
        base = os.path.join(CHANGES, "archive")
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else ():
            if name[:10] < DOCS_FROM:
                continue
            tasks = os.path.join(base, name, "tasks.md")
            group = documents_group(_read(tasks)) if os.path.isfile(tasks) else ""
            self.assertTrue(group, f"archive {name}: no Documents group")
            self.assertNotRegex(group, r"(?m)^- \[ \] ", f"archive {name}: a document task is left open")

    def test_documents_group_is_found(self):
        t = "# Tasks\n\n## 1. Code\n- [x] a\n\n## 2. Documents\n- [ ] docs/x.md\n\n## 3. Whole suite\n- Verify: y\n"
        self.assertEqual(documents_group(t), "## 2. Documents\n- [ ] docs/x.md\n\n")
        self.assertTrue(documents_group("## 5. The stand, docs and the spec gates\n- [x] a\n"))
        self.assertEqual(documents_group("## 1. Code\n- [x] a\n"), "")

    def test_delta_requirements_are_kept(self):
        """Every ### Requirement in an active delta carries Test:/Oracle:."""
        for name, path in _active_changes():
            for spec in _spec_files(path):
                rel = os.path.relpath(spec, ROOT)
                text = _read(spec)
                for block in re.split(r"\n(?=### Requirement:)", text)[1:]:
                    title = REQUIREMENT.match(block).group(1)
                    if not KEPT.search(block):
                        self.fail(f"{rel}: requirement «{title}» names no Test:/Oracle: line")

    def test_requirements_read_in_short_paragraphs(self):
        """A delta requirement is short paragraphs and lists, never one wall of text."""
        bad = []
        for name, path in _active_changes():
            if name in WALLS_FROZEN:
                continue
            for spec in _spec_files(path):
                rel = os.path.relpath(spec, ROOT)
                bad += [f"{rel}:{n}: {why}" for n, why in walls(_read(spec))]
        self.assertFalse(bad, "\n".join(bad))

    def test_walls_are_found(self):
        long = "A " + "word " * 80 + "SHALL end."
        text = "### Requirement: R\n" + "\n".join(["One SHALL be."] * 5) + "\n\n" + long + "\n- " + long + \
            "\n\n#### Scenario: s\n" + "\n".join(["- x"] * 6) + "\n"
        self.assertEqual([n for n, _ in walls(text)], [6, 8, 9])
        self.assertEqual(walls("### Requirement: R\nOne.\nTwo.\n\nThree.\n- a\n- b\nFour.\n"), [])

    def test_canon_requirements_are_kept_or_frozen(self):
        """Canon requirements carry Test:/Oracle: — or are the known frozen port-era list, which never grows."""
        unkept = set()
        for spec in _spec_files(SPECS):
            rel = Path(os.path.relpath(spec, ROOT)).as_posix()   # the frozen list names paths with /
            for block in re.split(r"\n(?=### Requirement:)", _read(spec))[1:]:
                title = REQUIREMENT.match(block).group(1)
                if not KEPT.search(block):
                    unkept.add((rel, title))
        new = unkept - CANON_UNKEPT
        self.assertFalse(new, f"canon requirements without Test:/Oracle: (add the tests, not the exception): {sorted(new)}")
        gone = CANON_UNKEPT - unkept
        self.assertFalse(gone, f"backfilled — remove from CANON_UNKEPT in tests/test_openspec_shape.py: {sorted(gone)}")


if __name__ == "__main__":
    unittest.main()
