"""D-214, segunda e terceira auditorias do PR #108: atualizar o worktree sem hook e a tabela.

(O "CI como portao" saiu da D-214 e e a D-218; o nome do arquivo ficou.)

- Com `core.hooksPath` relativo, ate `reset --hard` roda hook do PR: a recusa por
  head nao auditado e o import ensinam o `-c core.hooksPath=NUL`.
- `\\|` e barra literal seguida do pipe que separa celulas.
"""

from __future__ import annotations

import shutil
import unittest

from cloud_pr_sandbox import CLOUD_BODY, GREEN, CloudPrSandbox, git
from conftest_paths import ensure_core_importable


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class UpdateWithoutHooksTests(CloudPrSandbox, unittest.TestCase):
    def test_refusal_for_a_new_head_says_how_to_update_without_hooks(self) -> None:
        self.imported_and_audited()
        new_head = self.cloud_push("commit novo da nuvem\n")
        self.label(CLOUD_BODY, new_head, {new_head: GREEN})
        self.assertEqual(git(self.worktree, "fetch", "-q", "origin").returncode, 0)
        self.assertEqual(git(self.worktree, "reset", "-q", "--hard", f"origin/{self.task()['pr']['branch']}").returncode, 0)
        result = self.run_guia("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("git -c core.hooksPath=NUL reset --hard origin/<branch>", result.stdout + result.stderr)

    def test_import_says_how_to_update_without_hooks(self) -> None:
        self.assertIn("git -c core.hooksPath=NUL reset --hard", self.ok("queue", "import").stdout)


class PureProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_core_importable()

    def test_escaped_pipes_in_the_table(self) -> None:
        from _external_pr import parse_request_test_table

        backslash = "\\"
        body = ("| Pedido | Teste |\n|---|---|\n"
                f"| a {backslash}| b | c |\n"
                f"| caminho {backslash}{backslash}| teste |\n")
        self.assertEqual(parse_request_test_table(body), [
            {"request": "a | b", "test": "c"},
            {"request": f"caminho {backslash}{backslash}", "test": "teste"},
        ])


if __name__ == "__main__":
    unittest.main()
