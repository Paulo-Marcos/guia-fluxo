"""D-214, quarta auditoria do PR #108: o `worktree add` de um PR da nuvem nao roda hook do PR.

Com `core.hooksPath` relativo (`core/hooks`), o git acha os hooks no worktree que
esta criando: o checkout da branch do PR rodaria o `reference-transaction` que o
proprio PR trouxe - codigo nao auditado, antes do `audit --approve`. O Guia cria
esse worktree com `-c core.hooksPath=<null>`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

from cloud_pr_sandbox import BRANCH, CloudPrSandbox, git

HOOK = "core/hooks/reference-transaction"


def _raw_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """git SEM desligar hooks (o `git` do sandbox desliga): para o controle."""
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          cwd=cwd, capture_output=True, text=True, encoding="utf-8")


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class WorktreeAddRunsNoPrHookTests(CloudPrSandbox, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.marker = self.base / "hook-rodou.txt"
        hook = self.cloud / HOOK
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(f'#!/bin/sh\necho rodou >> "{self.marker.as_posix()}"\n', encoding="utf-8", newline="\n")
        for args in (("add", "-f", HOOK), ("update-index", "--chmod=+x", HOOK),
                     ("commit", "-q", "-m", "hook do PR"), ("push", "-q", "origin", BRANCH)):
            self.assertEqual(git(self.cloud, *args).returncode, 0, msg=str(args))
        self.assertEqual(git(self.main, "config", "core.hooksPath", "core/hooks").returncode, 0)

    def _control_runs_the_hook(self) -> bool:
        """Sem o -c, o checkout da branch roda o hook dela? (sem isso o teste nao prova nada)"""
        control = self.base / "controle"
        self.assertEqual(git(self.main, "fetch", "-q", "origin", BRANCH).returncode, 0)
        _raw_git(self.main, "worktree", "add", "--detach", str(control), f"origin/{BRANCH}")
        ran = self.marker.exists()
        git(self.main, "worktree", "remove", "--force", str(control))
        if self.marker.exists():
            os.remove(self.marker)
        return ran

    def test_worktree_add_of_a_cloud_pr_runs_no_hook_from_the_pr(self) -> None:
        if not self._control_runs_the_hook():
            self.skipTest("este git/sh nao rodou o hook nem sem o -c: nada a provar aqui")
        self.ok("queue", "import")
        self.ok("worktree", "add", "D-001")
        self.assertTrue((self.worktree / HOOK).is_file(), "o worktree tem o hook do PR")
        self.assertFalse(self.marker.exists(), "o hook do PR rodou no worktree add, antes da auditoria")


if __name__ == "__main__":
    unittest.main()
