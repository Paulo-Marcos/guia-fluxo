"""D-219: o `queue import` adota a auditoria aprovada que o dono comentou no PR da nuvem.

Vale so o comentario com o marcador do head VIVO, de `author_association OWNER`
e conta de pessoa (a mesma regra do `auditoria.yml`). Outra conta, bot, outro
SHA ou commit novo depois do marcador: nada adotado. Adotada, o ship do PC
segue sem `guia audit` local.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from cloud_pr_sandbox import CLOUD_BODY, CloudPrSandbox

REPORT = "Veredito: APROVADO\n\n- [DETALHE] app.txt:1 - texto\n"


class CloudAuditAdoptionTests(CloudPrSandbox, unittest.TestCase):
    def comment(self, sha: str, association: str = "OWNER", kind: str = "User", login: str = "dono") -> None:
        path = Path(str(self.fixture) + ".comments.json")
        comments = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        comments.append({"number": 7, "body": f"{REPORT}\n<!-- auditoria-aprovada sha={sha} -->\n",
                         "author_association": association, "user": {"login": login, "type": kind},
                         "html_url": "https://example.invalid/pull/7#c1", "created_at": "2026-12-02T10:00:00Z"})
        path.write_text(json.dumps(comments), encoding="utf-8")

    def test_owner_marker_on_the_live_head_is_adopted(self) -> None:
        self.comment(self.cloud_head)
        out = self.ok("queue", "import").stdout
        self.assertIn("auditoria aprovada adotada", out)
        audit = self.task()["audit"]
        self.assertEqual((audit["result"], audit["auditedSha"], audit["auditedPatchId"], audit["via"]),
                         ("approved", self.cloud_head, "p", "pr-comment"))
        self.assertEqual(audit["findings"], ["[DETALHE] app.txt:1 - texto"])
        self.assertEqual(audit["comment"]["by"], "dono")

    def test_ship_runs_without_a_local_audit_after_adoption(self) -> None:
        self.comment(self.cloud_head)
        self.ok("queue", "import")
        self.ok("worktree", "add", "D-001")
        shipped = self.run_guia("ship", "D-001", cwd=self.worktree)
        self.assertEqual(shipped.returncode, 0, shipped.stdout + shipped.stderr)
        self.assertEqual(self.task()["pr"]["shippedHead"], self.cloud_head)

    def test_marker_from_another_account_or_a_bot_is_not_adopted(self) -> None:
        self.comment(self.cloud_head, association="COLLABORATOR", login="colega")
        self.comment(self.cloud_head, kind="Bot", login="claude[bot]")
        out = self.ok("queue", "import").stdout
        self.assertNotIn("adotada", out)
        self.assertIn("nao vale", out)
        self.assertIn("colega", out)
        self.assertIsNone(self.task().get("audit"))

    def test_marker_of_another_sha_is_not_adopted(self) -> None:
        self.comment("e" * 40)
        self.ok("queue", "import")
        self.assertIsNone(self.task().get("audit"))

    def test_new_commit_after_the_marker_needs_a_new_marker(self) -> None:
        self.comment(self.cloud_head)
        self.ok("queue", "import")
        first = self.cloud_head
        newer = self.cloud_push("app da nuvem, corrigido\n")
        self.label(CLOUD_BODY, newer)
        self.ok("queue", "import")
        self.assertEqual(self.task()["audit"]["auditedSha"], first, "o marcador velho nao cobre o head novo")
        self.comment(newer)
        self.ok("queue", "import")
        self.assertEqual(self.task()["audit"]["auditedSha"], newer)

    def test_executor_pass_adopts_too(self) -> None:
        self.comment(self.cloud_head)
        out = self.ok("queue", "run").stdout
        self.assertIn("auditoria aprovada adotada", out)
        self.assertEqual(self.task()["audit"]["via"], "pr-comment")

    def test_already_adopted_head_is_quiet(self) -> None:
        self.comment(self.cloud_head)
        self.ok("queue", "import")
        out = self.ok("queue", "import").stdout
        self.assertNotIn("adotada", out)


if __name__ == "__main__":
    unittest.main()
