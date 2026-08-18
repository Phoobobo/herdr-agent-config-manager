"""CLI entrypoint tests."""

from __future__ import annotations

import contextlib
import io
import unittest
from unittest import mock

from agentcfg import cli


class CliTest(unittest.TestCase):
    @mock.patch("agentcfg.cli.cmd_tui", return_value=0)
    def test_no_subcommand_opens_tui(self, cmd_tui: mock.Mock) -> None:
        self.assertEqual(cli.main([]), 0)
        cmd_tui.assert_called_once_with()

    def test_console_is_not_an_exposed_subcommand(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["console"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
