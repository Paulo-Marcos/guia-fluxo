"""D-215, achados da auditoria do PR #106: o completo prometido nao aceita um delta.

`ship --full-gate` e `guia gate` prometem o portao completo. Num tree que so
passou em modo delta, eles rodam o completo de novo (antes, o registro do delta
pulava o portao) e a passagem completa substitui a delta no registro.
"""

from __future__ import annotations

import json
import unittest

from test_gate_delta import GateDeltaTests


class FullOnlyTests(GateDeltaTests):
    def test_full_gate_on_a_tree_that_only_passed_delta_runs_full(self) -> None:
        self._first_ship()
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x")
        self._ok(self.wt, "ship", "--body", "x", "--full-gate")
        self.assertEqual([p["mode"] for p in self._passes()], ["full", "delta", "full"])

    def test_guia_gate_on_a_tree_that_only_passed_delta_runs_full(self) -> None:
        self._first_ship()
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x")
        self._ok(self.wt, "gate")
        self.assertEqual([p["mode"] for p in self._passes()], ["full", "delta", "full"])
        recorded = json.loads((self.main / ".guia" / "gate-passed.json").read_text(encoding="utf-8"))["passed"]
        self.assertEqual(recorded[-1]["mode"], "full", "a passagem completa do mesmo tree substitui a delta")


# Herda o cenario, nao os testes: os de GateDeltaTests ja rodam no arquivo deles.
for _name in [n for n in dir(GateDeltaTests) if n.startswith("test_") and n not in FullOnlyTests.__dict__]:
    setattr(FullOnlyTests, _name, None)
del GateDeltaTests

if __name__ == "__main__":
    unittest.main()
