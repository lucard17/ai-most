"""Glossary hygiene (CLAUDE.md, Terminology): every link into docs/glossary.md lands on a real entry, every entry's
owning-definition target exists, and every entry is actually linked from somewhere (orphan terms drift).

The archive is exempt: archived changes freeze wording and paths at close-out time."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
GLOSSARY = os.path.join(ROOT, "docs", "glossary.md")


def _markdown_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "archive", ".work", "__pycache__")]
        for fn in filenames:
            if fn.endswith(".md"):
                yield os.path.join(dirpath, fn)


def _heading_anchors(text):
    """GitHub-style anchors from ### headings: lowercase, spaces to dashes."""
    return {re.sub(r"\s+", "-", h.strip().lower()) for h in re.findall(r"^### (.+)$", text, re.M)}


class Glossary(unittest.TestCase):
    def setUp(self):
        with open(GLOSSARY, encoding="utf-8") as fh:
            self.glossary = fh.read()
        self.anchors = _heading_anchors(self.glossary)

    def test_incoming_links_resolve(self):
        for path in _markdown_files():
            if os.path.realpath(path) == os.path.realpath(GLOSSARY):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in re.finditer(r"\]\([^)]*docs/glossary\.md#([^)]+)\)", text):
                self.assertIn(m.group(1), self.anchors,
                              "%s links to docs/glossary.md#%s, which has no such entry"
                              % (os.path.relpath(path, ROOT), m.group(1)))

    def test_relative_links_resolve(self):
        """An anchor can be right and the path still wrong: a delta in openspec/changes/<name>/specs/<cap>/ is deeper
        than the canon it will be applied into, and the same number of `../` lands inside openspec/."""
        for path in _markdown_files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in re.finditer(r"\]\(([^)\s]+)\)", text):
                target = m.group(1).split("#")[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = os.path.normpath(os.path.join(os.path.dirname(path), target))
                self.assertTrue(os.path.exists(resolved),
                                "%s links to %s, which resolves to missing %s"
                                % (os.path.relpath(path, ROOT), m.group(1), os.path.relpath(resolved, ROOT)))

    def test_entry_targets_exist(self):
        rel = re.findall(r"Defined in: \[`[^`]+`\]\(([^)]+)\)", self.glossary)
        self.assertGreater(len(rel), 0, "no 'Defined in' links parsed — the glossary format changed")
        for target in rel:
            target = target.split("#")[0]
            if not target.startswith("http"):
                self.assertTrue(os.path.exists(os.path.normpath(os.path.join(ROOT, "docs", target))),
                                "glossary points at missing %s" % target)

    def test_every_entry_is_linked(self):
        linked = set()
        for path in _markdown_files():
            if os.path.realpath(path) == os.path.realpath(GLOSSARY):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            linked.update(re.findall(r"docs/glossary\.md#([^)]+)\)", text))
        for anchor in sorted(self.anchors):
            self.assertIn(anchor, linked,
                          "glossary entry '%s' is linked from no document — define it where it is used or drop it"
                          % anchor)


if __name__ == "__main__":
    unittest.main()
