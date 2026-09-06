"""Tests for add / fanout / delete management against a synthetic HOME."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentcfg import manage as mng
from agentcfg import console


def _write_skill(root: Path, name: str, body: str = "hi") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name}\n---\n{body}\n", encoding="utf-8"
    )
    return d


class ManageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.mount = self.home / ".agents"
        os.environ["HERDR_ACM_HOME"] = str(self.home)
        os.environ["HERDR_ACM_MOUNT"] = str(self.mount)
        # Make two agent dirs exist so 'all' resolves to them.
        (self.home / ".claude" / "skills").mkdir(parents=True)
        (self.home / ".codex" / "skills").mkdir(parents=True)

    def tearDown(self) -> None:
        os.environ.pop("HERDR_ACM_HOME", None)
        os.environ.pop("HERDR_ACM_MOUNT", None)
        self.tmp.cleanup()

    def test_add_copies_to_store_and_links(self) -> None:
        source = _write_skill(self.home / "external", "newskill", body="X")
        plan = mng.plan_add(source, [".claude", ".codex"])
        verbs = sorted(i.verb for i in plan)
        self.assertEqual(verbs, ["link", "link", "store-copy"])

        res = mng.apply(plan, source=source)
        self.assertEqual(res["errors"], [])
        store_copy = self.mount / "skills" / "newskill"
        self.assertTrue(store_copy.is_dir())
        for agent in (".claude", ".codex"):
            link = self.home / agent / "skills" / "newskill"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), store_copy.resolve())

    def test_add_without_skill_md_errors(self) -> None:
        bad = self.home / "notaskill"
        bad.mkdir()
        plan = mng.plan_add(bad, [".claude"])
        self.assertEqual(plan[0].verb, "error")

    def test_fanout_links_missing_agents(self) -> None:
        _write_skill(self.mount / "skills", "shared", body="Y")
        # pre-link .claude only
        os.symlink(
            self.mount / "skills" / "shared",
            self.home / ".claude" / "skills" / "shared",
        )
        plan = mng.plan_fanout("shared", [".claude", ".codex"])
        by_agent = {i.agent: i.verb for i in plan}
        self.assertEqual(by_agent[".claude"], "skip")
        self.assertEqual(by_agent[".codex"], "link")
        mng.apply(plan)
        self.assertTrue(
            (self.home / ".codex" / "skills" / "shared").is_symlink()
        )

    def test_delete_removes_only_our_links(self) -> None:
        _write_skill(self.mount / "skills", "gone", body="Z")
        os.symlink(
            self.mount / "skills" / "gone",
            self.home / ".claude" / "skills" / "gone",
        )
        # .codex has a REAL dir of the same name — must not be deleted.
        real = _write_skill(self.home / ".codex" / "skills", "gone", body="REAL")

        plan = mng.plan_delete("gone", [".claude", ".codex"])
        by_agent = {i.agent: i.verb for i in plan}
        self.assertEqual(by_agent[".claude"], "unlink")
        self.assertEqual(by_agent[".codex"], "skip")

        mng.apply(plan)
        self.assertFalse(
            (self.home / ".claude" / "skills" / "gone").exists()
        )
        # Real dir preserved.
        self.assertTrue(real.is_dir())
        self.assertIn("REAL", (real / "SKILL.md").read_text())
        # Default deletion removes the canonical store copy too.
        self.assertFalse((self.mount / "skills" / "gone").exists())

    def test_delete_with_remove_store(self) -> None:
        _write_skill(self.mount / "skills", "purge", body="Z")
        os.symlink(
            self.mount / "skills" / "purge",
            self.home / ".claude" / "skills" / "purge",
        )
        plan = mng.plan_delete("purge", [".claude"], remove_store=True)
        self.assertIn("store-remove", [i.verb for i in plan])
        mng.apply(plan)
        self.assertFalse((self.mount / "skills" / "purge").exists())
        self.assertFalse(
            (self.home / ".claude" / "skills" / "purge").exists()
        )

    def test_archive_unlinks_managed_links_and_moves_store_copy(self) -> None:
        _write_skill(self.mount / "skills", "sleeping", body="Z")
        for agent in (".claude", ".codex"):
            os.symlink(
                self.mount / "skills" / "sleeping",
                self.home / agent / "skills" / "sleeping",
            )

        plan = mng.plan_archive("sleeping", [".claude", ".codex"])
        self.assertEqual(
            [item.verb for item in plan], ["unlink", "unlink", "archive-move"]
        )
        self.assertEqual(mng.apply(plan)["errors"], [])
        archived = self.mount / "skills-archived" / "sleeping"
        self.assertTrue(archived.is_dir())
        self.assertFalse((self.mount / "skills" / "sleeping").exists())
        self.assertFalse((self.home / ".claude" / "skills" / "sleeping").exists())
        self.assertEqual(mng.list_archived(), [archived])

    def test_unarchive_moves_store_copy_and_reinstalls_links(self) -> None:
        _write_skill(self.mount / "skills-archived", "awake", body="Z")

        plan = mng.plan_unarchive("awake", [".claude", ".codex"])
        self.assertEqual(
            [item.verb for item in plan], ["unarchive-move", "link", "link"]
        )
        self.assertEqual(mng.apply(plan)["errors"], [])
        store_copy = self.mount / "skills" / "awake"
        self.assertTrue(store_copy.is_dir())
        self.assertFalse((self.mount / "skills-archived" / "awake").exists())
        for agent in (".claude", ".codex"):
            self.assertEqual(
                (self.home / agent / "skills" / "awake").resolve(), store_copy.resolve()
            )

    def test_archive_does_not_overwrite_an_existing_archive(self) -> None:
        _write_skill(self.mount / "skills", "duplicate")
        _write_skill(self.mount / "skills-archived", "duplicate")
        plan = mng.plan_archive("duplicate", [".claude"])
        self.assertEqual(plan[0].verb, "error")

    @mock.patch("agentcfg.manage.subprocess.run")
    @mock.patch("agentcfg.manage.shutil.which", return_value="/usr/bin/npx")
    def test_update_delegates_to_npx_skills_update(
        self, _which: mock.Mock, run: mock.Mock
    ) -> None:
        run.return_value.returncode = 0

        code = mng.run_update(
            ["alpha", "beta"], global_only=True, yes=True
        )

        self.assertEqual(code, 0)
        run.assert_called_once_with(
            [
                "/usr/bin/npx", "skills", "update", "alpha", "beta",
                "--global", "--yes",
            ],
            check=False,
        )

    @mock.patch("agentcfg.manage.shutil.which", return_value=None)
    def test_update_requires_npx(self, _which: mock.Mock) -> None:
        with self.assertRaisesRegex(FileNotFoundError, "npx is required"):
            mng.run_update()

    def test_edit_selection_with_agent_store_links_everything(self) -> None:
        _write_skill(self.home / ".claude" / "skills", "editme", body="SRC")
        msg = console._save_skill_harness_selection(
            "editme", {".agent", ".claude", ".codex"}
        )
        self.assertIn("installed", msg)
        store = self.mount / "skills" / "editme"
        self.assertTrue(store.is_dir())
        for agent in (".claude", ".codex"):
            path = self.home / agent / "skills" / "editme"
            self.assertTrue(path.is_symlink())
            self.assertEqual(path.resolve(), store.resolve())

    def test_edit_selection_without_agent_links_to_existing_harness(self) -> None:
        source = _write_skill(self.home / ".claude" / "skills", "peer", body="SRC")
        msg = console._save_skill_harness_selection("peer", {".claude", ".codex"})
        self.assertIn("linked selected", msg)
        self.assertTrue(source.is_dir())
        codex = self.home / ".codex" / "skills" / "peer"
        self.assertTrue(codex.is_symlink())
        self.assertEqual(codex.resolve(), source.resolve())
        self.assertFalse((self.mount / "skills" / "peer").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
