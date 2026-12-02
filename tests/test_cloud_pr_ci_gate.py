"""D-214, achados da auditoria do PR #108: o "CI como portao" e o PR da nuvem depois do ship.

- O ship de PR da nuvem so roda com a auditoria aprovada no HEAD: o portao
  executa o codigo do PR (auditoria de head antigo tambem nao vale).
- "CI verde" e prova de que algo rodou no SHA exato: nenhum check, so pulados
  ou o PR no GitHub noutro head caem no portao local.
- Commit novo da nuvem depois do ship: a auditoria segue o head, o condutor
  pede outro ship e o `queue add` recusa a mensagem de squash velha.
"""

from __future__ import annotations

import json
import shutil
import unittest

from cloud_pr_sandbox import CLOUD_BODY, GREEN, CloudPrSandbox, git
from conftest_paths import ensure_core_importable

SKIPPED = [{"name": "pytest", "status": "completed", "conclusion": "skipped"}]


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class CloudShipNeedsTheAuditedHeadTests(CloudPrSandbox, unittest.TestCase):
    def test_ship_refuses_before_any_audit_and_runs_nothing(self) -> None:
        self.ok("queue", "import")
        self.ok("worktree", "add", "D-001")
        result = self.run_guia("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("audite o head antes do ship", result.stdout + result.stderr)
        self.assertFalse(self.gate_ran(), "o codigo do PR nao executa antes da auditoria")
        self.assertEqual(self.pr_body(), CLOUD_BODY, "recusa antes de tocar o PR")

    def test_an_audit_of_an_older_head_does_not_count(self) -> None:
        self.imported_and_audited()
        new_head = self.cloud_push("commit novo da nuvem\n")
        self.label(CLOUD_BODY, new_head, {new_head: GREEN})
        self.assertEqual(git(self.worktree, "pull", "-q", "--ff-only").returncode, 0)
        result = self.run_guia("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("a auditoria aprovada e do head", result.stdout + result.stderr)
        self.assertFalse(self.gate_ran())


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class CiProofTests(CloudPrSandbox, unittest.TestCase):
    def _ship_falls_back(self, why: str) -> None:
        out = self.ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertIn(why, out.stderr)
        self.assertTrue(self.gate_ran(), "sem prova do CI, o portao local roda")
        self.assertNotIn("CI do PR verde", self.pr_body())

    def test_pr_on_github_at_another_head_runs_the_local_gate(self) -> None:
        self.imported_and_audited()
        self.set_pr_head("e" * 40)
        self._ship_falls_back("o PR no GitHub esta em eeeeeeeeeeee")

    def test_no_checks_is_not_green_even_with_nochecks_merge(self) -> None:
        self.process["delivery"]["queue"] = {"noChecks": "merge"}
        self.write_process()
        self.label(CLOUD_BODY, self.cloud_head, {})
        self.imported_and_audited()
        self._ship_falls_back("nenhum check rodou neste commit")

    def test_only_skipped_checks_prove_nothing(self) -> None:
        self.label(CLOUD_BODY, self.cloud_head, {self.cloud_head: SKIPPED})
        self.imported_and_audited()
        self._ship_falls_back("nenhum check passou")

    def test_checks_of_another_sha_do_not_count(self) -> None:
        self.label(CLOUD_BODY, self.cloud_head, {"d" * 40: GREEN})
        self.imported_and_audited()
        self._ship_falls_back("nenhum check rodou neste commit")


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class NewCloudCommitAfterShipTests(CloudPrSandbox, unittest.TestCase):
    def _next(self) -> dict:
        return json.loads(self.ok("next", "D-001", "--json").stdout)

    def test_new_head_needs_audit_then_ship_before_queue_add(self) -> None:
        self.imported_and_audited()
        self.ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertEqual(self.task()["pr"]["shippedHead"], self.cloud_head)

        new_head = self.cloud_push("commit novo da nuvem\n")
        self.label(CLOUD_BODY, new_head, {new_head: GREEN})
        self.assertEqual(git(self.worktree, "pull", "-q", "--ff-only").returncode, 0)
        self.audit()
        self.assertEqual(self.task()["pr"]["head"], new_head, "a auditoria grava o head do PR agora")
        self.assertEqual(self._next()["step"], "ship", "a mensagem e de outro head: ship, nao audit nem queue add")
        refused = self.run_guia("queue", "add", "D-001")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("rode o ship de novo", refused.stdout + refused.stderr)

        self.ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertEqual(self.task()["pr"]["shippedHead"], new_head)
        self.ok("queue", "add", "D-001")


class PureRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_core_importable()

    def test_ci_verdict(self) -> None:
        from _external_pr import ci_verdict

        def run(conclusion: str | None, status: str = "completed") -> dict:
            return {"name": f"j-{conclusion}", "status": status, "conclusion": conclusion}

        self.assertEqual(ci_verdict([])[0], False)
        self.assertEqual(ci_verdict([run("success"), run(None, "in_progress")])[0], False)
        self.assertEqual(ci_verdict([run("success"), run("failure")])[0], False)
        self.assertEqual(ci_verdict([run("success"), run("cancelled")])[0], False, "cancelado nao prova")
        self.assertEqual(ci_verdict([run("skipped"), run("neutral")])[0], False)
        proved, detail = ci_verdict([run("success"), run("skipped")])
        self.assertTrue(proved)
        self.assertIn("1 pulado", detail)

    def test_unaudited_head_and_stale_message(self) -> None:
        from _external_pr import stale_message, unaudited_head

        audited = {"audit": {"result": "approved", "auditedSha": "a" * 40}}
        self.assertIsNone(unaudited_head(audited, "a" * 40))
        self.assertIn("e do head", unaudited_head(audited, "b" * 40))
        self.assertIn("audite o head", unaudited_head({"audit": {"result": "rejected", "auditedSha": "a" * 40}}, "a" * 40))
        cloud = {"id": "D-001", "pr": {"source": "cloud", "shippedHead": "a" * 40}}
        self.assertIsNone(stale_message(cloud, "a" * 40))
        self.assertIn("rode o ship de novo", stale_message(cloud, "b" * 40))
        self.assertIsNone(stale_message({"id": "D-002", "pr": {"shippedHead": "a" * 40}}, "b" * 40),
                          "PR do PC: rebase fora do ship (D-162) segue valendo")

    def test_table_inside_a_code_fence_is_an_example(self) -> None:
        from _external_pr import parse_request_test_table

        body = ("Exemplo:\n\n```markdown\n| Pedido | Teste |\n|---|---|\n| falso | falso |\n```\n\n"
                "| Pedido | Teste |\n|---|---|\n| real | tests/x.py |\n")
        self.assertEqual(parse_request_test_table(body), [{"request": "real", "test": "tests/x.py"}])


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class ImportKeepsTheRecordedPrTests(CloudPrSandbox, unittest.TestCase):
    def test_import_never_overwrites_another_or_the_same_recorded_pr(self) -> None:
        self.ok("queue", "import")
        self.ok("ready", "D-001", "--request-test", "a :: b")  # volta a um status importavel
        recorded = self.task()["pr"]
        self.ok("queue", "import")
        self.assertEqual(self.task()["pr"], recorded, "o mesmo PR, ja gravado, fica como esta")
        path = self.main / ".guia" / "tasks.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["tasks"][0]["pr"] = {"number": 3, "branch": "d-001-outra"}
        path.write_text(json.dumps(data), encoding="utf-8")
        out = self.ok("queue", "import").stdout
        self.assertIn("ja tem o PR #3", out)
        self.assertEqual(self.task()["pr"]["number"], 3)


if __name__ == "__main__":
    unittest.main()
