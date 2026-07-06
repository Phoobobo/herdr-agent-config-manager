"""Tests for detection + organize against a synthetic HOME fixture.

Run with:  python3 scripts/test_organize.py
No third-party deps; uses only stdlib unittest. Every test builds a throwaway
$HOME under a temp dir and points the library at it via HERDR_ACM_HOME /
HERDR_ACM_MOUNT, so real user config is never touched.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from agentcfg import inventory as acm
from agentcfg import organize as org


def _write_skill(root: Path, name: str, body: str = "hello") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: test skill {name}\n---\n{body}\n",
        encoding="utf-8",
    )
    return d


class OrganizeFixtureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.mount = self.home / ".agents"
        os.environ["HERDR_ACM_HOME"] = str(self.home)
        os.environ["HERDR_ACM_MOUNT"] = str(self.mount)

    def tearDown(self) -> None:
        os.environ.pop("HERDR_ACM_HOME", None)
        os.environ.pop("HERDR_ACM_MOUNT", None)
        self.tmp.cleanup()

    # --- detection ---------------------------------------------------------- #

    def test_detects_scattered_and_symlinked(self) -> None:
        # .codex has a real (scattered) skill.
        _write_skill(self.home / ".codex" / "skills", "alpha")
        # .claude symlinks a skill into the store (already centralized).
        store = self.mount / "skills"
        _write_skill(store, "beta")
        (self.home / ".claude" / "skills").mkdir(parents=True)
        os.symlink(store / "beta", self.home / ".claude" / "skills" / "beta")

        reports = {r.agent: r for r in acm.scan_all(base=self.home)}
        codex = reports[".codex"]
        claude = reports[".claude"]
        self.assertEqual([s.name for s in codex.skills], ["alpha"])
        self.assertFalse(codex.skills[0].is_symlink)
        self.assertEqual([s.name for s in claude.skills], ["beta"])
        self.assertTrue(claude.skills[0].is_symlink)

    def test_builtin_root_flagged(self) -> None:
        _write_skill(self.home / ".trae" / "builtin", "gamma")
        report = acm.scan_agent(".trae", base=self.home)
        names = {s.name: s for s in report.skills}
        self.assertIn("gamma", names)
        self.assertTrue(names["gamma"].builtin)

    def test_folded_frontmatter_description(self) -> None:
        d = self.home / ".codex" / "skills" / "folded"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            "---\nname: folded\ndescription: >-\n"
            "  first line\n  second line\nlicense: MIT\n---\n",
            encoding="utf-8",
        )
        report = acm.scan_agent(".codex", base=self.home)
        self.assertEqual(report.skills[0].description, "first line second line")

    # --- organize: move-link ------------------------------------------------ #

    def test_organize_moves_scattered_and_links(self) -> None:
        skill = _write_skill(self.home / ".codex" / "skills", "alpha")
        self.assertFalse(skill.is_symlink())

        plan = org.build_plan(base=self.home)
        verbs = {(i.agent, i.name): i.verb for i in plan}
        self.assertEqual(verbs[(".codex", "alpha")], "move-link")

        res = org.apply_plan(plan)
        self.assertEqual(res["applied"]["move-link"], 1)
        self.assertEqual(res["errors"], [])

        # Original is now a symlink; store holds the real dir.
        self.assertTrue(skill.is_symlink())
        store_copy = self.mount / "skills" / "alpha"
        self.assertTrue(store_copy.is_dir())
        self.assertFalse(store_copy.is_symlink())
        self.assertEqual(skill.resolve(), store_copy.resolve())
        # Content preserved.
        self.assertIn("test skill alpha", (store_copy / "SKILL.md").read_text())

    # --- organize: identical -> link --------------------------------------- #

    def test_identical_skill_becomes_link(self) -> None:
        _write_skill(self.mount / "skills", "dup", body="same")
        scattered = _write_skill(self.home / ".codex" / "skills", "dup", body="same")

        plan = org.build_plan(base=self.home)
        item = next(i for i in plan if i.name == "dup")
        self.assertEqual(item.verb, "link")

        org.apply_plan(plan)
        self.assertTrue(scattered.is_symlink())
        self.assertEqual(
            scattered.resolve(), (self.mount / "skills" / "dup").resolve()
        )

    # --- organize: conflict is never overwritten --------------------------- #

    def test_conflict_skipped_by_default(self) -> None:
        _write_skill(self.mount / "skills", "clash", body="STORE-VERSION")
        scattered = _write_skill(
            self.home / ".codex" / "skills", "clash", body="AGENT-VERSION"
        )

        plan = org.build_plan(base=self.home)
        item = next(i for i in plan if i.name == "clash")
        self.assertEqual(item.verb, "conflict")

        org.apply_plan(plan)
        # Untouched: still a real dir, store keeps its version.
        self.assertFalse(scattered.is_symlink())
        self.assertIn("AGENT-VERSION", (scattered / "SKILL.md").read_text())
        self.assertIn(
            "STORE-VERSION",
            (self.mount / "skills" / "clash" / "SKILL.md").read_text(),
        )

    def test_conflict_rename_policy(self) -> None:
        _write_skill(self.mount / "skills", "clash", body="STORE")
        _write_skill(self.home / ".codex" / "skills", "clash", body="AGENT")

        plan = org.build_plan(base=self.home, conflict="rename")
        item = next(i for i in plan if i.name == "clash")
        self.assertEqual(item.verb, "move-link")
        self.assertTrue(item.dest.endswith("clash@codex"))

        org.apply_plan(plan)
        self.assertTrue((self.mount / "skills" / "clash@codex").is_dir())
        # Original store copy untouched.
        self.assertIn(
            "STORE", (self.mount / "skills" / "clash" / "SKILL.md").read_text()
        )

    # --- organize: builtin never moved ------------------------------------- #

    def test_builtin_not_organized(self) -> None:
        builtin = _write_skill(self.home / ".trae" / "builtin", "native")
        plan = org.build_plan(base=self.home)
        item = next(i for i in plan if i.name == "native")
        self.assertEqual(item.verb, "skip-builtin")
        org.apply_plan(plan)
        self.assertFalse(builtin.is_symlink())  # untouched

    # --- organize: idempotent ---------------------------------------------- #

    def test_organize_idempotent(self) -> None:
        _write_skill(self.home / ".codex" / "skills", "alpha")
        org.apply_plan(org.build_plan(base=self.home))
        # Second pass: nothing actionable, already-linked.
        plan2 = org.build_plan(base=self.home)
        verbs = {i.verb for i in plan2 if i.name == "alpha"}
        self.assertEqual(verbs, {"already-linked"})
        res2 = org.apply_plan(plan2)
        self.assertEqual(res2["applied"]["move-link"], 0)
        self.assertEqual(res2["applied"]["link"], 0)

    # --- organize: same skill name across two agents ----------------------- #

    def test_same_name_across_agents(self) -> None:
        # Both agents ship an identical skill named "shared", store is empty.
        a = _write_skill(self.home / ".codex" / "skills", "shared", body="X")
        b = _write_skill(self.home / ".cursor" / "skills", "shared", body="X")

        plan = org.build_plan(base=self.home)
        by_agent = {i.agent: i.verb for i in plan if i.name == "shared"}
        # First agent (.codex, scanned earlier) moves; the second links.
        self.assertEqual(by_agent[".codex"], "move-link")
        self.assertEqual(by_agent[".cursor"], "link")

        res = org.apply_plan(plan)
        self.assertEqual(res["errors"], [])
        store_copy = self.mount / "skills" / "shared"
        self.assertTrue(store_copy.is_dir() and not store_copy.is_symlink())
        # Both agent entries now symlink to the single store copy.
        self.assertTrue(a.is_symlink() and b.is_symlink())
        self.assertEqual(a.resolve(), store_copy.resolve())
        self.assertEqual(b.resolve(), store_copy.resolve())

    def test_same_name_divergent_second_agent_conflicts(self) -> None:
        _write_skill(self.home / ".codex" / "skills", "d", body="ONE")
        _write_skill(self.home / ".cursor" / "skills", "d", body="TWO")

        plan = org.build_plan(base=self.home)
        by_agent = {i.agent: i.verb for i in plan if i.name == "d"}
        self.assertEqual(by_agent[".codex"], "move-link")
        self.assertEqual(by_agent[".cursor"], "conflict")

        res = org.apply_plan(plan)
        self.assertEqual(res["errors"], [])
        # cursor copy untouched (still real dir with its own content).
        cursor_copy = self.home / ".cursor" / "skills" / "d"
        self.assertFalse(cursor_copy.is_symlink())
        self.assertIn("TWO", (cursor_copy / "SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
