"""D-215: re-ship enxuto - o ship entrega ao portao do projeto o modo e a base.

O portao do teste e um script que grava `GUIA_GATE_MODE`, `GUIA_GATE_BASE` e
`GUIA_GATE_REASON` num log; cada linha e uma passada. O primeiro ship e sempre
completo; o re-ship de uma correcao pequena roda em delta desde o head da
ultima passagem completa; caminho sensivel, base nova e `--full-gate` voltam ao
completo; `delivery.gate.delta` troca o comando no modo delta.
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

RECORDER = """
import json, os, sys
with open(sys.argv[1], "a", encoding="utf-8") as out:
    out.write(json.dumps({"tag": sys.argv[2], "mode": os.environ.get("GUIA_GATE_MODE"),
                          "base": os.environ.get("GUIA_GATE_BASE"),
                          "reason": os.environ.get("GUIA_GATE_REASON")}) + "\\n")
sys.exit(int(os.environ.get("GATE_EXIT", "0")))
"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class GateDeltaTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.engine = base / "plugin" / "bin"
        self.engine.mkdir(parents=True)
        for src in CORE_SRC.glob("*.py"):
            if not src.name.startswith("__"):
                shutil.copy2(src, self.engine / src.name)
        shutil.copy2(CORE_LOCK / "lock_api.py", self.engine / "lock_api.py")
        recorder = base / "recorder.py"
        recorder.write_text(RECORDER, encoding="utf-8")
        self.log = base / "gate.log"
        python = Path(sys.executable).as_posix()
        self.full_cmd = f"{python} {recorder.as_posix()} {self.log.as_posix()} full-cmd"
        self.delta_cmd = f"{python} {recorder.as_posix()} {self.log.as_posix()} delta-cmd"
        remote = base / "remote.git"
        self.main = base / "app"
        (self.main / ".guia").mkdir(parents=True)
        self.process = {"delivery": {"mode": "pr", "changelog": {"style": "fragments"},
                                     "gate": {"full": [self.full_cmd]}}}
        self._write_process()
        (self.main / ".gitignore").write_text(".guia/*\n!.guia/process.json\n", encoding="utf-8")
        (self.main / "app.py").write_text("".join(f"linha {i}\n" for i in range(40)), encoding="utf-8")
        _git(base, "init", "-q", "--bare", str(remote))
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "init"),
                     ("remote", "add", "origin", str(remote)), ("push", "-q", "-u", "origin", "main")):
            self.assertEqual(_git(self.main, *args).returncode, 0, msg=str(args))
        self.fixture = base / "gh.json"
        self.fixture.write_text(json.dumps({"__auth__": True}), encoding="utf-8")
        self._ok(self.main, "feature", "Mostrar a nota")
        self._ok(self.main, "worktree", "add", "D-001")
        self.wt = base / "app-worktrees" / "d001"
        self._commit("nota.py", "".join(f"nota {i}\n" for i in range(120)))
        self._ok(self.wt, "ready", "--file", "nota.py", "--request-test", "nota :: tests/test_nota.py")
        self._ok(self.wt, "changelog", "add", "--text", "Mostra a nota (D-001).")
        _git(self.wt, "add", "changelog.d")
        _git(self.wt, "commit", "-q", "-m", "fragmento")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_process(self) -> None:
        (self.main / ".guia" / "process.json").write_text(json.dumps(self.process), encoding="utf-8")

    def _commit(self, name: str, content: str) -> None:
        path = self.wt / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        _git(self.wt, "add", name)
        _git(self.wt, "commit", "-q", "-m", name)

    def _run(self, cwd: Path, *args: str, gate_exit: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.engine / "guia.py"), *args],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GUIA_GH_FIXTURE": str(self.fixture), "GATE_EXIT": str(gate_exit)},
        )

    def _ok(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        result = self._run(cwd, *args)
        self.assertEqual(result.returncode, 0, msg=f"{args}: {result.stdout}{result.stderr}")
        return result

    def _passes(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def _head(self) -> str:
        return _git(self.wt, "rev-parse", "HEAD").stdout.strip()

    def _first_ship(self) -> str:
        self._ok(self.wt, "ship", "--body", "x")
        return self._head()

    def _small_fix(self) -> None:
        self._commit("nota.py", "".join(f"nota {i}\n" for i in range(120)) + "nota corrigida\n")

    def test_first_ship_is_always_full_with_an_empty_base(self) -> None:
        result = self._ok(self.wt, "ship", "--body", "x")
        [gate] = self._passes()
        self.assertEqual((gate["mode"], gate["base"], gate["tag"]), ("full", "", "full-cmd"))
        self.assertIn("primeiro ship", gate["reason"])
        self.assertIn("modo COMPLETO", result.stderr)
        recorded = json.loads((self.main / ".guia" / "gate-passed.json").read_text(encoding="utf-8"))["passed"]
        self.assertEqual((recorded[-1]["task"], recorded[-1]["mode"]), ("D-001", "full"))

    def test_reship_of_a_small_fix_runs_delta_from_the_last_full_head(self) -> None:
        full_head = self._first_ship()
        self._small_fix()
        result = self._ok(self.wt, "ship", "--body", "x")
        gate = self._passes()[-1]
        self.assertEqual((gate["mode"], gate["base"]), ("delta", full_head))
        self.assertEqual(gate["reason"], "")
        self.assertIn("modo DELTA", result.stderr)
        self.assertIn("CI do PR segue juiz completo", result.stderr)

    def test_delta_base_stays_on_the_last_full_pass_not_on_the_last_delta(self) -> None:
        full_head = self._first_ship()
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x")
        self._commit("nota.py", "".join(f"nota {i}\n" for i in range(120)) + "nota corrigida de novo\n")
        self._ok(self.wt, "ship", "--body", "x")
        gate = self._passes()[-1]
        self.assertEqual((gate["mode"], gate["base"]), ("delta", full_head))

    def test_sensitive_path_forces_full(self) -> None:
        full_head = self._first_ship()
        self._commit("package.json", "{}\n")
        self._ok(self.wt, "ship", "--body", "x")
        gate = self._passes()[-1]
        self.assertEqual((gate["mode"], gate["base"]), ("full", full_head))
        self.assertIn("caminho sensivel", gate["reason"])
        self.assertIn("package.json", gate["reason"])

    def test_full_gate_flag_forces_full(self) -> None:
        self._first_ship()
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x", "--full-gate")
        gate = self._passes()[-1]
        self.assertEqual(gate["mode"], "full")
        self.assertIn("--full-gate", gate["reason"])

    def test_gate_delta_command_replaces_the_full_one_in_delta_mode(self) -> None:
        self.process["delivery"]["gate"]["delta"] = [self.delta_cmd]
        self._write_process()
        self._first_ship()
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x")
        tags = [(p["tag"], p["mode"]) for p in self._passes()]
        self.assertEqual(tags, [("full-cmd", "full"), ("delta-cmd", "delta")])

    def test_new_base_since_the_full_pass_forces_full(self) -> None:
        self._first_ship()
        (self.main / "outro.py").write_text("outro\n", encoding="utf-8")
        _git(self.main, "add", "outro.py")
        _git(self.main, "commit", "-q", "-m", "main andou")
        _git(self.main, "push", "-q", "origin", "main")
        _git(self.wt, "fetch", "-q", "origin")
        self.assertEqual(_git(self.wt, "merge", "-q", "--no-edit", "origin/main").returncode, 0)
        self._small_fix()
        self._ok(self.wt, "ship", "--body", "x")
        gate = self._passes()[-1]
        self.assertEqual(gate["mode"], "full")
        self.assertIn("base do PR mudou", gate["reason"], "a combinacao com a main e outra: completo")

    def test_rebased_branch_loses_the_full_pass_and_runs_full(self) -> None:
        self._first_ship()
        (self.wt / "nota.py").write_text("".join(f"nota {i}\n" for i in range(120)) + "reescrita\n",
                                         encoding="utf-8")
        _git(self.wt, "add", "nota.py")
        self.assertEqual(_git(self.wt, "commit", "-q", "--amend", "-m", "reescrita").returncode, 0)
        self._run(self.wt, "ship", "--body", "x")  # o push sem --force e recusado depois; o portao ja rodou
        gate = self._passes()[-1]
        self.assertEqual(gate["mode"], "full")
        self.assertIn("historico do HEAD", gate["reason"])

    def test_failing_delta_gate_refuses_and_names_the_mode(self) -> None:
        self._first_ship()
        self._small_fix()
        result = self._run(self.wt, "ship", "--body", "x", gate_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[modo delta]", result.stdout + result.stderr)

    def test_guia_gate_is_always_full_and_records_the_task(self) -> None:
        self._ok(self.wt, "gate")
        [gate] = self._passes()
        self.assertEqual(gate["mode"], "full")
        recorded = json.loads((self.main / ".guia" / "gate-passed.json").read_text(encoding="utf-8"))["passed"]
        self.assertEqual((recorded[-1]["task"], recorded[-1]["mode"]), ("D-001", "full"))


if __name__ == "__main__":
    unittest.main()
