"""D-216, reauditoria do PR #107: o hotfix nao tira um congelamento que nao e dele.

Congelamento anterior a D-216 (`frozenReason` sem `frozen`) deixa o hotfix
integrar, mas o squash verde do hotfix nao o descongela: so `queue resume`.
Sem a guarda em `_thaw`, este caminho (`_watch_main_ci -> _thaw`) descongelaria.
"""

from __future__ import annotations

import json
import unittest

from test_queue_freeze_scope import FreezeScopeExecutorTests


class LegacyFreezeHotfixTests(FreezeScopeExecutorTests):
    def test_green_hotfix_does_not_thaw_a_legacy_freeze(self) -> None:
        self._queued("D-001", 1)
        self._queued("D-003", 3, priority="hotfix")  # squash verde (mainCi padrao = pass)
        path = self.main / ".guia" / "queue.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["frozenReason"] = "main vermelha em 17b29a45 (antes da D-216)"
        data.pop("frozen", None)
        path.write_text(json.dumps(data), encoding="utf-8")
        out = self._ok("queue", "run").stdout
        self.assertEqual(self._pr(3)["state"], "MERGED", "o hotfix integra na fila congelada")
        self.assertNotIn("DESCONGELADA", out)
        self.assertIsNotNone(self._queue()["frozenReason"], "so o dono tira o congelamento antigo")
        self.assertEqual(self._pr(1)["state"], "OPEN")


for _name in [n for n in dir(FreezeScopeExecutorTests) if n.startswith("test_") and n not in LegacyFreezeHotfixTests.__dict__]:
    setattr(LegacyFreezeHotfixTests, _name, None)
del FreezeScopeExecutorTests

if __name__ == "__main__":
    unittest.main()
