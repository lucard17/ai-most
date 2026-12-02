"""OpenSpec shape (openspec/config.yaml, rules): an active change is a titled proposal with Why / What changes /
Impact, tasks grouped with a check command, and every requirement (canon or delta) names the tests that keep it.
The rule exists because a 02.12 external change landed in its author's own format and the review did not catch it —
what is not checked is not a rule. The canon is held at its current list: a new unkept requirement fails, the
port-era ones below are backfilled as their area is touched, never grown.
The archive is exempt (frozen at close-out), like in test_glossary.py."""
import os
import re
import unittest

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
KEPT = re.compile(r"^(?:Test:|Oracle:)", re.M)


def _active_changes():
    if not os.path.isdir(CHANGES):
        return
    for name in sorted(os.listdir(CHANGES)):
        path = os.path.join(CHANGES, name)
        if name != "archive" and os.path.isdir(path):
            yield name, path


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

    def test_canon_requirements_are_kept_or_frozen(self):
        """Canon requirements carry Test:/Oracle: — or are the known frozen port-era list, which never grows."""
        unkept = set()
        for spec in _spec_files(SPECS):
            rel = os.path.relpath(spec, ROOT)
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
