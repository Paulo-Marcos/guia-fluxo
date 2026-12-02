"""D-214: PR da nuvem (rotulo `guia:fila`) segue um caminho so ate a fila.

A sessao na nuvem nao alcanca o `.guia/` do PC: abre o PR e poe o rotulo. O
`queue import` (ou o executor ao iniciar) grava o PR NA DEMANDA, achada pela
branch `d-NNN-*`: status `Em PR`, `pr.source = "cloud"` e a tabela Pedido ->
Teste lida do corpo. Nao entra na fila. No PC: `worktree add` segue a branch,
`audit --approve` no head, `ship` (portao + mensagem de squash, mantendo o
corpo da nuvem) e `queue add`.

Antes (0.12.0) o import punha o item em `Na fila` sem auditoria nem mensagem,
e o fluxo travava: o ship recusava `Na fila`, o queue add recusava sem a
mensagem. O item legado que ja esta numa fila segue destravado pelo mesmo
caminho.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest_paths import CORE_LOCK, CORE_SRC

CLOUD_BODY = """Demanda D-001, aberta pela nuvem.

## O que muda e por quê

A nota aparece para o aluno.

## Pedido → teste

| Pedido | Teste |
|---|---|
| Mostrar a nota | `tests/test_nota.py`::"mostra a nota" |
| Nota com barra \\| no texto | idem::"escapa a barra" |

## Portão (no SHA abc)

| Passo | Resultado |
|---|---|
| `pytest` | ok |
"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class CloudPrPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.main = base / "app"
        (self.main / "core" / "src").mkdir(parents=True)
        (self.main / "core" / "lock").mkdir(parents=True)
        for src in CORE_SRC.glob("*.py"):
            if not src.name.startswith("__"):
                shutil.copy2(src, self.main / "core" / "src" / src.name)
        shutil.copy2(CORE_LOCK / "lock_api.py", self.main / "core" / "lock" / "lock_api.py")
        (self.main / ".guia").mkdir()
        (self.main / ".guia" / "process.json").write_text(json.dumps({"delivery": {
            "mode": "pr", "commit": {"format": "gitmoji-conventional"}, "gate": {"full": ["git --version"]},
        }}), encoding="utf-8")
        (self.main / ".gitignore").write_text(".guia/*\n!.guia/process.json\ncore/\n", encoding="utf-8")
        (self.main / "app.txt").write_text("app\n", encoding="utf-8")
        remote = base / "remote.git"
        _git(base, "init", "-q", "--bare", str(remote))
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "init"),
                     ("remote", "add", "origin", str(remote)), ("push", "-q", "-u", "origin", "main")):
            self.assertEqual(_git(self.main, *args).returncode, 0, msg=str(args))
        # a "nuvem": clona, commita numa branch de demanda e empurra
        cloud = base / "nuvem"
        self.assertEqual(_git(base, "clone", "-q", str(remote), str(cloud)).returncode, 0)
        self.assertEqual(_git(cloud, "checkout", "-q", "-b", "d-001-feito-na-nuvem", "origin/main").returncode, 0)
        (cloud / "app.txt").write_text("app da nuvem\n", encoding="utf-8")
        for args in (("commit", "-q", "-am", "nuvem"), ("push", "-q", "origin", "d-001-feito-na-nuvem")):
            self.assertEqual(_git(cloud, *args).returncode, 0, msg=str(args))
        self.cloud_head = _git(cloud, "rev-parse", "HEAD").stdout.strip()
        self.fixture = base / "gh.json"
        self._label(CLOUD_BODY)
        self._ok("feature", "Feito na nuvem")
        self.base = base
        self.worktree = base / "app-worktrees" / "d001"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _label(self, body: str) -> None:
        """O PR #7 da nuvem, com rotulo, e o PR #8 de uma branch sem demanda."""
        url = "https://example.invalid/pull/7"
        self.fixture.write_text(json.dumps({"__auth__": True, "__labeled__": [
            {"number": 7, "title": "feito na nuvem", "headRefName": "d-001-feito-na-nuvem",
             "headRefOid": self.cloud_head, "url": url, "body": body},
            {"number": 8, "title": "sem demanda", "headRefName": "feature-solta", "headRefOid": "f" * 40},
        ], self._runs_key(): {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success"}]},
        }), encoding="utf-8")
        self._prs_file().write_text(json.dumps([
            {"number": 7, "url": url, "headRef": "d-001-feito-na-nuvem", "head": self.cloud_head, "body": body,
             "title": "feito na nuvem", "state": "OPEN", "mergeState": "CLEAN", "checks": "pass",
             "patchIds": {self.cloud_head: "p"}},
        ]), encoding="utf-8")

    def _runs_key(self) -> str:
        return f"repos/{{owner}}/{{repo}}/commits/{self.cloud_head}/check-runs?per_page=100"

    def _prs_file(self) -> Path:
        return Path(str(self.fixture) + ".prs.json")

    def _run(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.main / "core" / "src" / "guia.py"), *args],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GUIA_GH_FIXTURE": str(self.fixture)},
        )

    def _ok(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        result = self._run(cwd or self.main, *args)
        self.assertEqual(result.returncode, 0, msg=f"{args}: {result.stdout}{result.stderr}")
        return result

    def _queue_items(self) -> list[dict]:
        path = self.main / ".guia" / "queue.json"
        return json.loads(path.read_text(encoding="utf-8"))["items"] if path.exists() else []

    def _task(self) -> dict:
        return json.loads((self.main / ".guia" / "tasks.json").read_text(encoding="utf-8"))["tasks"][0]

    def _pr_body(self) -> str:
        return json.loads(self._prs_file().read_text(encoding="utf-8"))[0]["body"]

    def _audit(self, text: str = "Sem achados. Recomendacao: integrar.\n") -> None:
        report = self.base / "auditoria.md"
        report.write_text(text, encoding="utf-8")
        self._ok("audit", "D-001", "--report", str(report), "--approve", cwd=self.worktree)

    def test_import_records_the_pr_on_the_demand_and_not_in_the_queue(self) -> None:
        out = self._ok("queue", "import").stdout
        self.assertEqual(self._queue_items(), [], "a fila so recebe o que o queue add confere")
        task = self._task()
        self.assertEqual(task["status"], "Em PR")
        self.assertEqual((task["pr"]["number"], task["pr"]["head"], task["pr"]["source"]), (7, self.cloud_head, "cloud"))
        self.assertEqual(task["requestToTest"], [
            {"request": "Mostrar a nota", "test": '`tests/test_nota.py`::"mostra a nota"'},
            {"request": "Nota com barra | no texto", "test": 'idem::"escapa a barra"'},
        ], "a tabela vem do corpo do PR; a do portao, logo abaixo, nao entra")
        self.assertIn("feature-solta", out, "PR sem demanda so gera aviso")
        self.assertIn("audit --approve", out, "o import diz o proximo passo")
        self._ok("queue", "import")
        self.assertEqual(self._task()["pr"]["importedAt"], task["pr"]["importedAt"], "importar de novo nao muda nada")

    def test_executor_imports_but_never_integrates_without_audit(self) -> None:
        self._ok("approve", "--all")
        self._ok("queue", "run")
        self.assertEqual(self._queue_items(), [])
        self.assertEqual(self._task()["status"], "Em PR")
        self.assertNotIn("merged", json.loads(self._prs_file().read_text(encoding="utf-8"))[0])

    def test_one_path_audit_ship_queue_add_keeps_the_cloud_body(self) -> None:
        self._ok("queue", "import")
        self._ok("worktree", "add", "D-001")
        self.assertEqual(_git(self.worktree, "rev-parse", "HEAD").stdout.strip(), self.cloud_head,
                         "o worktree segue a branch da nuvem")
        self._audit()
        self._ok("ship", "D-001", "--no-changelog", "mudanca da nuvem", cwd=self.worktree)
        body = self._pr_body()
        self.assertTrue(body.startswith(CLOUD_BODY.rstrip()), "o corpo da nuvem fica inteiro, no comeco")
        for piece in ("<!-- guia:ship -->", f"CI do PR verde no head auditado {self.cloud_head[:12]}",
                      "Mensagem de squash", "feat(D-001): Feito na nuvem", "Sem fragmento de CHANGELOG: mudanca da nuvem"):
            self.assertIn(piece, body)
        self.assertFalse(self._gate_ran(), "CI verde no head auditado: o CI e o portao, o local nao roda")
        self.assertNotIn("### Pedido → Teste", body, "o corpo ja tem a tabela: o bloco nao a repete")
        self.assertTrue((self.main / ".guia" / "queue" / "D-001.msg").is_file())
        task = self._task()
        self.assertEqual((task["status"], task["pr"]["source"]), ("Em PR", "cloud"))
        # o proximo ship troca o bloco, nao empilha outro
        self._ok("ship", "D-001", "--no-changelog", "mudanca da nuvem", cwd=self.worktree)
        self.assertEqual(self._pr_body().count("<!-- guia:ship -->"), 1)

        self._ok("queue", "add", "D-001")
        self.assertEqual(self._queue_items()[0]["auditedSha"], self.cloud_head)
        self._ok("queue", "import")
        self.assertEqual(self._task()["status"], "Na fila", "o rotulo que ficou no PR nao volta a demanda atras")
        self._ok("approve", "D-001")
        self._ok("queue", "run")
        self.assertEqual(self._queue_items(), [])
        self.assertEqual(self._task()["status"], "Integrada")

    def _gate_ran(self) -> bool:
        return (self.main / ".guia" / "gate-passed.json").exists()

    def _set_checks(self, conclusion: str) -> None:
        data = json.loads(self.fixture.read_text(encoding="utf-8"))
        data[self._runs_key()]["check_runs"][0]["conclusion"] = conclusion
        self.fixture.write_text(json.dumps(data), encoding="utf-8")

    def test_red_or_pending_ci_falls_back_to_the_local_gate(self) -> None:
        self._ok("queue", "import")
        self._ok("worktree", "add", "D-001")
        self._audit()
        self._set_checks("failure")
        out = self._ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertIn("o CI nao provou o commit", out.stderr)
        self.assertTrue(self._gate_ran(), "sem CI verde, o portao local roda")
        self.assertIn("Portão: `git --version` - portao ja passou neste tree", self._pr_body())

    def test_rerun_gate_runs_the_local_gate_even_with_green_ci(self) -> None:
        self._ok("queue", "import")
        self._ok("worktree", "add", "D-001")
        self._audit()
        self._ok("ship", "D-001", "--no-changelog", "x", "--rerun-gate", cwd=self.worktree)
        self.assertTrue(self._gate_ran())
        self.assertNotIn("CI do PR verde", self._pr_body())

    def test_unaudited_head_never_takes_the_ci_as_gate(self) -> None:
        self._ok("queue", "import")
        self._ok("worktree", "add", "D-001")
        result = self._run(self.worktree, "ship", "D-001", "--no-changelog", "x")
        self.assertNotEqual(result.returncode, 0, "sem auditoria no head, o ship recusa: o portao executaria o PR")
        self.assertIn("audite o head antes do ship", result.stdout + result.stderr)
        self.assertFalse(self._gate_ran())

    def test_ship_without_a_table_anywhere_refuses_and_says_where_it_looked(self) -> None:
        self._label("Corpo sem tabela.\n")
        self._ok("queue", "import")
        self._ok("worktree", "add", "D-001")
        self._audit()
        result = self._run(self.worktree, "ship", "D-001", "--no-changelog", "x")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nem no corpo do PR da nuvem", result.stdout + result.stderr)
        self.assertEqual(self._pr_body(), "Corpo sem tabela.\n", "recusa antes de tocar o PR")

    def test_ship_puts_the_demand_table_in_the_block_when_the_body_has_none(self) -> None:
        self._label("Corpo sem tabela.\n")
        self._ok("queue", "import")
        self._ok("ready", "D-001", "--request-test", "mostrar a nota :: tests/test_nota.py")
        self._ok("worktree", "add", "D-001")
        self._audit()
        self._ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        body = self._pr_body()
        self.assertTrue(body.startswith("Corpo sem tabela."))
        self.assertIn("| mostrar a nota | tests/test_nota.py |", body)
        self.assertEqual(self._task()["pr"]["source"], "cloud", "o ready no meio nao apaga a origem do PR")

    def test_legacy_item_from_the_old_import_gets_unstuck_by_the_same_path(self) -> None:
        # o estado que o 0.12.0 deixava: item na fila sem auditoria nem mensagem, demanda em Na fila
        path = self.main / ".guia" / "tasks.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["tasks"][0].update(status="Na fila", pr={"number": 7, "branch": "d-001-feito-na-nuvem", "head": self.cloud_head})
        path.write_text(json.dumps(data), encoding="utf-8")
        (self.main / ".guia" / "queue.json").write_text(json.dumps({"schemaVersion": 1, "paused": False, "items": [{
            "id": "D-001", "pr": 7, "branch": "d-001-feito-na-nuvem", "head": self.cloud_head,
            "enqueuedAt": "2026-12-01T10:00:00", "enqueuedBy": "cloud-label", "priority": "normal",
            "dependsOn": [], "auditedSha": None, "auditedPatchId": None, "approval": None,
            "mergeMessageFile": ".guia/queue/D-001.msg", "state": "waiting", "attempts": 0, "log": [],
        }]}), encoding="utf-8")
        self.assertIn("sem auditoria", json.loads(self._ok("queue", "--json").stdout)["items"][0]["waiting"])
        self._ok("worktree", "add", "D-001")
        self._audit("Sem achados.\n")
        waiting = json.loads(self._ok("queue", "--json").stdout)["items"][0]["waiting"]
        self.assertIn("auditoria aprovada na demanda", waiting, "a lista ve a auditoria gravada na demanda")
        self._ok("ship", "D-001", "--no-changelog", "x", cwd=self.worktree)
        self.assertTrue(self._pr_body().startswith(CLOUD_BODY.rstrip()), "o corpo da nuvem fica")
        self.assertEqual(self._task()["status"], "Na fila")
        self._ok("queue", "add", "D-001")
        self.assertEqual(self._queue_items()[0]["auditedSha"], self.cloud_head)
        self._ok("approve", "D-001")
        self._ok("queue", "run")
        self.assertEqual(self._task()["status"], "Integrada")


class RequestTestTableTests(unittest.TestCase):
    """A tabela do corpo do PR, nos formatos que a nuvem escreve."""

    @classmethod
    def setUpClass(cls) -> None:
        from conftest_paths import ensure_core_importable

        ensure_core_importable()

    def test_reads_by_header_whatever_the_section_title(self) -> None:
        from _external_pr import parse_request_test_table

        for title in ("## Pedido → teste", "## Pedido -> Teste", "**Testes**", ""):
            body = f"{title}\n\n| pedido | TESTE |\n|:--|--:|\n| a | b |\n|  c  |  |\nfim\n| x | y |\n"
            self.assertEqual(parse_request_test_table(body),
                             [{"request": "a", "test": "b"}, {"request": "c", "test": "faltando"}], title)

    def test_no_table_is_empty(self) -> None:
        from _external_pr import parse_request_test_table

        self.assertEqual(parse_request_test_table("| Passo | Resultado |\n|---|---|\n| lint | ok |\n"), [])
        self.assertEqual(parse_request_test_table(""), [])

    def test_cloud_body_keeps_the_original_and_replaces_its_own_block(self) -> None:
        from _external_pr import build_cloud_pr_body

        task = {"id": "D-001", "requestToTest": [{"request": "a", "test": "b"}]}
        first = build_cloud_pr_body("Corpo da nuvem.\n", task, "`x` - passou", "feat: y\n\ncorpo", None, "rodape")
        second = build_cloud_pr_body(first + "\nnota do revisor\n", task, "`x` - passou de novo", "feat: y", None, None)
        self.assertTrue(second.startswith("Corpo da nuvem."))
        self.assertIn("nota do revisor", second, "o que veio depois do bloco fica")
        self.assertEqual(second.count("<!-- guia:ship -->"), 1)
        self.assertIn("passou de novo", second)
        self.assertNotIn("rodape", second)


if __name__ == "__main__":
    unittest.main()
