"""D-216: a fila congela so pelo que importa, e o hotfix integra na fila congelada.

Medido no gerador-cortes (0.12.0): a fila congelou tres vezes - duas por
advisory npm novo numa dependencia nao tocada e uma por `Dependabot Updates`
vermelho na main (job dinamico, nem obrigatorio nem CI do projeto). O dono
rodou `queue resume` na mao, e a fila congelada nao integrava nem o HOTFIX que
deixaria a main verde.

`delivery.queue.freezeOn`: `required` (padrao: obrigatorios da protecao; sem
protecao, os runs do `push`), lista de nomes ou `all`. Congelada, so `hotfix`
integra, com CI verde no head rebaseado; main verde descongela sozinha. O
GitHub e roteirizado pelo fixture; o git e real.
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

from conftest_paths import CORE_LOCK, CORE_SRC, ensure_core_importable

ensure_core_importable()

import _main_ci  # noqa: E402

A, B, C = "a" * 40, "b" * 40, "c" * 40
GREEN = {"status": "completed", "conclusion": "success"}
RED = {"status": "completed", "conclusion": "failure"}


def _run_of(name: str, verdict: dict, event: str = "push") -> dict:
    return {"name": name, "event": event, **verdict}


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )


class SelectSignalsTests(unittest.TestCase):
    """A regra pura: o que julga a main em cada escopo."""

    def test_default_without_protection_ignores_dynamic_and_scheduled_runs(self) -> None:
        runs = [_run_of("CI", GREEN), _run_of("Dependabot Updates", RED, "dynamic"),
                _run_of("Nightly audit", RED, "schedule")]
        selected, note = _main_ci.select_signals("required", [], runs, [], None)
        self.assertEqual([s["name"] for s in selected], ["CI"])
        self.assertIn("Dependabot Updates (dynamic)", note)

    def test_required_checks_ignore_a_red_check_outside_the_policy(self) -> None:
        checks = [{"name": "test", **GREEN}, {"name": "npm audit", **RED}]
        selected, note = _main_ci.select_signals("required", [], [], checks, ["test"])
        self.assertEqual([s["name"] for s in selected], ["test"])
        self.assertIn("obrigatorios", note)

    def test_required_check_not_reported_is_pending_while_the_push_ci_runs(self) -> None:
        runs = [{"name": "CI", "event": "push", "status": "in_progress", "conclusion": None}]
        selected, _note = _main_ci.select_signals("required", [], runs, [], ["test"])
        self.assertEqual(selected, [{"name": "test", "status": "queued", "conclusion": None}])

    def test_required_never_reported_on_main_falls_back_to_the_push_runs(self) -> None:
        """O status da auditoria e obrigatorio no PR, mas nunca chega no commit da main."""
        runs = [_run_of("CI", GREEN)]
        selected, note = _main_ci.select_signals("required", [], runs, [], ["Auditoria registrada"])
        self.assertEqual([s["name"] for s in selected], ["CI"])
        self.assertIn("julgado pelos runs do push", note)

    def test_configured_names_match_workflows_or_checks(self) -> None:
        runs = [_run_of("CI", GREEN), _run_of("Security", RED)]
        checks = [{"name": "lint", **GREEN}]
        selected, _note = _main_ci.select_signals("names", ["CI", "lint"], runs, checks, None)
        self.assertEqual(sorted(s["name"] for s in selected), ["CI", "lint"])

    def test_all_keeps_the_previous_behaviour(self) -> None:
        runs = [_run_of("CI", GREEN), _run_of("Dependabot Updates", RED, "dynamic")]
        selected, _note = _main_ci.select_signals("all", [], runs, [], None)
        self.assertEqual(len(selected), 2)

    def test_freeze_scope_validates(self) -> None:
        self.assertEqual(_main_ci.freeze_scope({}), ("required", []))
        self.assertEqual(_main_ci.freeze_scope({"freezeOn": ["CI"]}), ("names", ["CI"]))
        self.assertEqual(_main_ci.freeze_scope({"freezeOn": "all"}), ("all", []))
        for bad in ("requried", [], [""], 3):
            with self.assertRaises(SystemExit):
                _main_ci.freeze_scope({"freezeOn": bad})


@unittest.skipUnless(shutil.which("git"), "git nao disponivel")
class FreezeScopeExecutorTests(unittest.TestCase):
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
        self.process = {"delivery": {"mode": "pr", "queue": {}}}
        self._save_process()
        (self.main / ".gitignore").write_text(".guia/*\n!.guia/process.json\ncore/\n", encoding="utf-8")
        (self.main / "app.txt").write_text("app\n", encoding="utf-8")
        remote = base / "remote.git"
        _git(base, "init", "-q", "--bare", str(remote))
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "init"),
                     ("remote", "add", "origin", str(remote)), ("push", "-q", "-u", "origin", "main")):
            self.assertEqual(_git(self.main, *args).returncode, 0, msg=str(args))
        self.fixture = base / "gh.json"
        self.gh: dict = {"__auth__": True}
        self._save_gh()
        self.prs: list[dict] = []
        for title in ("primeira", "segunda", "terceira"):
            self._ok("feature", title)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _save_process(self) -> None:
        (self.main / ".guia" / "process.json").write_text(json.dumps(self.process), encoding="utf-8")

    def _save_gh(self) -> None:
        self.fixture.write_text(json.dumps(self.gh), encoding="utf-8")

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "core/src/guia.py", *args],
            cwd=self.main, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GUIA_GH_FIXTURE": str(self.fixture)},
        )

    def _ok(self, *args: str) -> subprocess.CompletedProcess[str]:
        result = self._run(*args)
        self.assertEqual(result.returncode, 0, msg=f"{args}: {result.stdout}{result.stderr}")
        return result

    def _queued(self, task_id: str, number: int, priority: str = "normal", **pr: object) -> None:
        path = self.main / ".guia" / "tasks.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for task in data["tasks"]:
            if task["id"] == task_id:
                task["status"] = "Em PR"
                task["pr"] = {"number": number, "url": "u", "branch": f"b{number}", "head": A}
                task["audit"] = {"result": "approved", "auditedSha": A, "auditedPatchId": "p"}
        path.write_text(json.dumps(data), encoding="utf-8")
        (self.main / ".guia" / "queue").mkdir(exist_ok=True)
        (self.main / ".guia" / "queue" / f"{task_id}.msg").write_text(f"x({task_id}): t\n\ncorpo\n", encoding="utf-8")
        entry = {"number": number, "head": A, "state": "OPEN", "mergeState": "CLEAN", "checks": "pass",
                 "patchIds": {A: "p", B: "p"}, "squashSha": f"{number:040x}"}
        entry.update(pr)
        self.prs.append(entry)
        Path(str(self.fixture) + ".prs.json").write_text(json.dumps(self.prs), encoding="utf-8")
        self._ok("queue", "add", task_id, "--priority", priority)
        self._ok("approve", task_id)

    def _queue(self) -> dict:
        return json.loads((self.main / ".guia" / "queue.json").read_text(encoding="utf-8"))

    def _pr(self, number: int) -> dict:
        prs = json.loads(Path(str(self.fixture) + ".prs.json").read_text(encoding="utf-8"))
        return next(pr for pr in prs if pr["number"] == number)

    def _freeze_with_d001(self) -> None:
        self._queued("D-001", 1, mainRuns=[_run_of("CI", RED)])
        self._ok("queue", "run")
        self.assertIn("vermelha", self._queue()["frozenReason"])

    def test_red_dependabot_updates_on_main_does_not_freeze(self) -> None:
        self._queued("D-001", 1, mainRuns=[_run_of("CI", GREEN), _run_of("Dependabot Updates", RED, "dynamic")])
        self._queued("D-002", 2)
        out = self._ok("queue", "run").stdout
        self.assertIsNone(self._queue()["frozenReason"])
        self.assertNotIn("FILA CONGELADA", out)
        self.assertEqual(self._queue()["items"], [], "a fila seguiu e integrou a D-002")

    def test_red_check_outside_the_required_ones_does_not_freeze(self) -> None:
        self.gh["__requiredChecks__"] = ["test"]
        self._save_gh()
        self._queued("D-001", 1, mainRuns=[_run_of("CI", RED)],
                     mainCheckRuns=[{"name": "test", **GREEN}, {"name": "npm audit", **RED}])
        out = self._ok("queue", "run").stdout
        self.assertIsNone(self._queue()["frozenReason"])
        self.assertIn("obrigatorios (test)", out)

    def test_red_required_check_still_freezes(self) -> None:
        self.gh["__requiredChecks__"] = ["test"]
        self._save_gh()
        self._queued("D-001", 1, mainCheckRuns=[{"name": "test", **RED}])
        out = self._ok("queue", "run").stdout
        self.assertIn("FILA CONGELADA", out)
        self.assertEqual(self._queue()["frozen"]["checks"], ["test"])

    def test_configured_names_and_all(self) -> None:
        self.process["delivery"]["queue"]["freezeOn"] = ["CI"]
        self._save_process()
        self._queued("D-001", 1, mainRuns=[_run_of("CI", GREEN), _run_of("Security", RED)])
        self._ok("queue", "run")
        self.assertIsNone(self._queue()["frozenReason"])
        self.process["delivery"]["queue"]["freezeOn"] = "all"
        self._save_process()
        self._queued("D-002", 2, mainRuns=[_run_of("CI", GREEN), _run_of("Dependabot Updates", RED, "dynamic")])
        self._ok("queue", "run")
        self.assertIn("Dependabot Updates", self._queue()["frozenReason"])

    def test_unknown_freeze_on_is_refused(self) -> None:
        self.process["delivery"]["queue"]["freezeOn"] = "requried"
        self._save_process()
        self._queued("D-001", 1)
        result = self._run("queue", "run")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("freezeOn", result.stdout + result.stderr)

    def test_hotfix_integrates_on_a_frozen_queue_after_rebase_and_thaws_it(self) -> None:
        self._freeze_with_d001()
        self._queued("D-002", 2)
        self._queued("D-003", 3, priority="hotfix", behind=True, afterUpdate={"head": B, "checks": "pass"})
        out = self._ok("queue", "run").stdout
        hotfix = self._pr(3)
        self.assertEqual(hotfix["state"], "MERGED")
        self.assertEqual(hotfix["merged"]["matchHead"], B, "integra o head rebaseado sobre a main vermelha")
        self.assertIn("hotfix rebaseado", out)
        self.assertIn("FILA DESCONGELADA", out)
        queue = self._queue()
        self.assertIsNone(queue["frozenReason"])
        self.assertIsNone(queue["frozen"])
        self.assertEqual(queue["items"], [], "descongelada, a D-002 integrou na mesma passada")

    def test_frozen_queue_holds_normal_items(self) -> None:
        self._freeze_with_d001()
        self._queued("D-002", 2)
        out = self._ok("queue", "run").stdout
        self.assertEqual(self._pr(2)["state"], "OPEN")
        self.assertIn("so hotfix", out)
        self.assertIn("hotfix", self._ok("queue").stdout)

    def test_hotfix_with_red_ci_is_not_bypassed(self) -> None:
        self._freeze_with_d001()
        self._queued("D-003", 3, priority="hotfix", checks="fail", failing=["test"])
        out = self._ok("queue", "run").stdout
        self.assertEqual(self._pr(3)["state"], "OPEN")
        self.assertIn("DEVOLVIDA", out)
        self.assertIsNotNone(self._queue()["frozenReason"], "segue congelada")

    def test_hotfix_that_leaves_main_red_keeps_it_frozen(self) -> None:
        self._freeze_with_d001()
        self._queued("D-003", 3, priority="hotfix", mainRuns=[_run_of("CI", RED)])
        self._ok("queue", "run")
        self.assertEqual(self._pr(3)["state"], "MERGED")
        self.assertIn("PR #3", self._queue()["frozenReason"])

    def test_main_turned_green_by_hand_thaws_on_the_next_run(self) -> None:
        self._freeze_with_d001()
        self._queued("D-002", 2)
        self.gh["__mainTip__"] = C
        self.gh["__commits__"] = {C: {"mainRuns": [_run_of("CI", GREEN)]}}
        self._save_gh()
        out = self._ok("queue", "run").stdout
        self.assertIn("FILA DESCONGELADA", out)
        self.assertEqual(self._pr(2)["state"], "MERGED")

    def test_owner_pause_is_not_thawed_and_resume_clears_the_freeze(self) -> None:
        self._freeze_with_d001()
        self._ok("queue", "pause", "--reason", "dono olhando")
        self.gh["__mainTip__"] = C
        self.gh["__commits__"] = {C: {"mainRuns": [_run_of("CI", GREEN)]}}
        self._save_gh()
        self._queued("D-003", 3, priority="hotfix")
        self._ok("queue", "run")
        self.assertEqual(self._pr(3)["state"], "OPEN", "pausa do dono para tudo, hotfix tambem")
        self._ok("queue", "resume")
        queue = self._queue()
        self.assertIsNone(queue["frozenReason"])
        self.assertIsNone(queue["frozen"])


if __name__ == "__main__":
    unittest.main()
