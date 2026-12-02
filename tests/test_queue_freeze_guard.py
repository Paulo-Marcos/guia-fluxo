"""D-216, achados da auditoria do PR #107: o portao da fila nao afrouxa.

- `delivery.queue.freezeOn` mal escrito recusa ANTES de qualquer merge (validado
  so no CI da main, ele deixava integrar sem acompanhar a combinacao).
- Congelamento anterior a D-216 (`frozenReason` sem `frozen`) nao e tirado por
  uma main verde: so `queue resume` do dono.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from test_queue_freeze_scope import GREEN, FreezeScopeExecutorTests, _run_of

C = "c" * 40


class FreezeGuardTests(FreezeScopeExecutorTests):
    def test_unknown_freeze_on_refuses_before_any_merge(self) -> None:
        self.process["delivery"]["queue"]["freezeOn"] = "requried"
        self._save_process()
        self._queued("D-001", 1)
        result = self._run("queue", "run")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("freezeOn", result.stdout + result.stderr)
        self.assertEqual(self._pr(1)["state"], "OPEN", "nenhum PR entra com a regra de congelamento ilegivel")

    def test_legacy_freeze_is_not_thawed_by_a_green_main(self) -> None:
        self._queued("D-001", 1)
        path = self.main / ".guia" / "queue.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["frozenReason"] = "main vermelha em 17b29a45 (antes da D-216)"
        data.pop("frozen", None)
        path.write_text(json.dumps(data), encoding="utf-8")
        self.gh["__mainTip__"] = C
        self.gh["__commits__"] = {C: {"mainRuns": [_run_of("CI", GREEN)]}}
        self._save_gh()
        out = self._ok("queue", "run").stdout
        self.assertNotIn("DESCONGELADA", out)
        self.assertIn("queue resume", out)
        self.assertEqual(self._pr(1)["state"], "OPEN")
        self.assertIn("anterior a D-216", self._ok("queue").stdout)
        self._ok("queue", "resume")
        self._ok("queue", "run")
        self.assertEqual(self._pr(1)["state"], "MERGED")


# Herda o cenario, nao os testes: os de FreezeScopeExecutorTests ja rodam no arquivo deles.
for _name in [n for n in dir(FreezeScopeExecutorTests) if n.startswith("test_") and n not in FreezeGuardTests.__dict__]:
    setattr(FreezeGuardTests, _name, None)
del FreezeScopeExecutorTests

if __name__ == "__main__":
    unittest.main()
