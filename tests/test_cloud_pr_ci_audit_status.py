"""D-214: o status da auditoria nao prova o commit no "CI como portao".

O CI do commit vem do `gh_commit_check_runs` da D-216, que junta check runs e
status de commit. O workflow de auditoria grava o status
`delivery.audit.statusContext` como `success` quando o marcador aparece: sozinho,
ele "provaria" um commit em que nenhum teste rodou. Fica fora da prova.
"""

from __future__ import annotations

import shutil
import unittest

from cloud_pr_sandbox import CLOUD_BODY, GREEN, CloudPrSandbox
from conftest_paths import ensure_core_importable

AUDIT_CONTEXT = "Auditoria registrada"
AUDIT_STATUS = [{"name": AUDIT_CONTEXT, "status": "completed", "conclusion": "success"}]


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class AuditStatusIsNotCiTests(CloudPrSandbox, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.process["delivery"]["audit"] = {"statusContext": AUDIT_CONTEXT}
        self.write_process()

    def test_only_the_audit_status_runs_the_local_gate(self) -> None:
        self.label(CLOUD_BODY, self.cloud_head, {self.cloud_head: AUDIT_STATUS})
        self.imported_and_audited()
        out = self.ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertIn("nenhum check rodou neste commit", out.stderr)
        self.assertTrue(self.gate_ran())

    def test_audit_status_next_to_real_checks_still_lets_the_ci_be_the_gate(self) -> None:
        self.label(CLOUD_BODY, self.cloud_head, {self.cloud_head: GREEN + AUDIT_STATUS})
        self.imported_and_audited()
        self.ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertFalse(self.gate_ran())
        self.assertIn("1 check(s) com sucesso", self.pr_body())


class ProofSignalsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_core_importable()

    def test_drops_only_the_configured_audit_context(self) -> None:
        from _external_pr import proof_signals

        runs = GREEN + AUDIT_STATUS
        self.assertEqual(proof_signals(runs, {"delivery": {"audit": {"statusContext": AUDIT_CONTEXT}}}), GREEN)
        self.assertEqual(proof_signals(runs, {}), runs, "sem contexto configurado, nada sai")


if __name__ == "__main__":
    unittest.main()
