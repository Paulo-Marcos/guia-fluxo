"""D-214, segunda auditoria do PR #108: o "CI como portao" so vale com prova de TESTE.

- Com checks obrigatorios na base, todos presentes e com sucesso (pulado nao vale).
- Sem eles, so check runs contam: status de commit (deploy, bot, qualquer conta
  com statuses:write) nao prova teste, e job pulado ao lado de um verde tambem nao.
- O status da auditoria nunca conta, mesmo sem `delivery.audit.statusContext`
  (o padrao `Auditoria registrada` sai sempre).
- Leitura dos checks que falha, ou `--full-gate`, caem no portao local.
- A recusa por head nao auditado ensina a atualizar o worktree sem rodar hook do PR.
"""

from __future__ import annotations

import json
import shutil
import unittest

from cloud_pr_sandbox import CLOUD_BODY, GREEN, CloudPrSandbox, git
from conftest_paths import ensure_core_importable

LINT = {"name": "lint", "status": "completed", "conclusion": "success"}
PYTEST_SKIPPED = {"name": "pytest", "status": "completed", "conclusion": "skipped"}
DEPLOY = {"name": "Vercel - Preview", "status": "completed", "conclusion": "success"}
AUDIT = {"name": "Auditoria registrada", "status": "completed", "conclusion": "success"}


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class CiProofTests(CloudPrSandbox, unittest.TestCase):
    def _signals(self, check_runs: list[dict], statuses: list[dict] | None = None,
                 required: list[str] | None = None, error: str | None = None) -> None:
        self.label(CLOUD_BODY, self.cloud_head, {self.cloud_head: check_runs})
        data = json.loads(self.fixture.read_text(encoding="utf-8"))
        key = f"repos/{{owner}}/{{repo}}/commits/{self.cloud_head}/check-runs?per_page=100"
        data[key]["statuses"] = statuses or []
        if error:
            data[key]["error"] = error
        if required:
            data["__requiredChecks__"] = required
        self.fixture.write_text(json.dumps(data), encoding="utf-8")

    def _ship(self, *extra: str) -> str:
        self.imported_and_audited()
        return self.ok("ship", "D-001", "--no-changelog", "x", *extra, cwd=self.worktree).stderr

    def _local(self, why: str, *extra: str) -> None:
        self.assertIn(why, self._ship(*extra))
        self.assertTrue(self.gate_ran(), "sem prova de teste, o portao local roda")
        self.assertNotIn("CI do PR verde", self.pr_body())

    def test_required_checks_all_green_let_the_ci_be_the_gate(self) -> None:
        self._signals(GREEN, statuses=[{"name": "ci/jenkins", "status": "completed", "conclusion": "success"}],
                      required=["pytest", "ci/jenkins", "Auditoria registrada"])
        self._ship()
        self.assertFalse(self.gate_ran())
        self.assertIn("obrigatorios da base", self.pr_body())

    def test_a_missing_required_check_runs_the_local_gate(self) -> None:
        self._signals(GREEN, required=["pytest", "e2e"])
        self._local("faltam checks obrigatorios: e2e")

    def test_a_skipped_required_check_runs_the_local_gate(self) -> None:
        self._signals([LINT, PYTEST_SKIPPED], required=["lint", "pytest"])
        self._local("check obrigatorio pulado ou neutro: pytest")

    def test_a_third_party_status_alone_is_not_a_test(self) -> None:
        self._signals([], statuses=[DEPLOY])
        self._local("nenhum check rodou neste commit")

    def test_a_skipped_job_next_to_a_green_one_is_not_proof(self) -> None:
        self._signals([LINT, PYTEST_SKIPPED])
        self._local("job pulado nao prova: pytest")

    def test_the_default_audit_context_never_counts_even_unconfigured(self) -> None:
        self._signals([AUDIT], statuses=[AUDIT])
        self._local("nenhum check rodou neste commit")

    def test_a_failed_read_runs_the_local_gate(self) -> None:
        self._signals(GREEN, error="HTTP 502")
        self._local("sem ler os checks do commit (HTTP 502)")

    def test_full_gate_forces_the_local_gate(self) -> None:
        self._signals(GREEN)
        self._local("--rerun-gate/--full-gate pediu o portao local", "--full-gate")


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
        self.assertIn("git reset --hard origin/<branch>", result.stdout + result.stderr)

    def test_import_says_how_to_update_without_hooks(self) -> None:
        self.assertIn("reset --hard", self.ok("queue", "import").stdout)


class PureProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_core_importable()

    def test_ci_proof_rules(self) -> None:
        from _external_pr import ci_proof

        run = {"kind": "check_run", "status": "completed", "conclusion": "success", "name": "pytest"}
        status = {"kind": "status", "status": "completed", "conclusion": "success", "name": "deploy"}
        self.assertTrue(ci_proof([run], None)[0])
        self.assertFalse(ci_proof([status], None)[0], "status de commit nao prova teste sem obrigatorios")
        self.assertTrue(ci_proof([status], ["deploy"])[0], "o dono declarou o status como obrigatorio")
        self.assertFalse(ci_proof([run], ["pytest", "e2e"])[0])
        running = {**run, "status": "in_progress", "conclusion": None}
        self.assertIn("ainda rodando", ci_proof([running], None)[1])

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

    def test_audit_contexts_include_the_default(self) -> None:
        from _external_pr import audit_contexts

        self.assertIn("Auditoria registrada", audit_contexts())


if __name__ == "__main__":
    unittest.main()
