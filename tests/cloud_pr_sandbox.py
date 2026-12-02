"""Sandbox de um PR da nuvem para os testes da D-214 (nao e coletado: nao comeca com test_).

Um app com remoto bare, a "nuvem" (um clone que empurra a branch `d-001-*`),
o motor copiado e o `gh` pelo fixture (`GUIA_GH_FIXTURE`): o PR #7 com rotulo
`guia:fila`, seus checks por SHA (`repos/{owner}/{repo}/commits/<sha>/check-runs`)
e o PR #8 de uma branch sem demanda.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from conftest_paths import CORE_LOCK, CORE_SRC

BRANCH = "d-001-feito-na-nuvem"
CLOUD_BODY = """Demanda D-001, aberta pela nuvem.

## Pedido → teste

| Pedido | Teste |
|---|---|
| Mostrar a nota | `tests/test_nota.py`::"mostra a nota" |
"""
GREEN = [{"name": "pytest", "status": "completed", "conclusion": "success"}]


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )


class CloudPrSandbox:
    """Mixin de unittest.TestCase: `setUp` monta o app, a nuvem e o fixture."""

    def setUp(self) -> None:  # noqa: D401 - unittest
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.main = self.base / "app"
        (self.main / "core" / "src").mkdir(parents=True)
        (self.main / "core" / "lock").mkdir(parents=True)
        for src in CORE_SRC.glob("*.py"):
            if not src.name.startswith("__"):
                shutil.copy2(src, self.main / "core" / "src" / src.name)
        shutil.copy2(CORE_LOCK / "lock_api.py", self.main / "core" / "lock" / "lock_api.py")
        (self.main / ".guia").mkdir()
        self.process: dict[str, Any] = {"delivery": {
            "mode": "pr", "commit": {"format": "gitmoji-conventional"}, "gate": {"full": ["git --version"]},
        }}
        self.write_process()
        (self.main / ".gitignore").write_text(".guia/*\n!.guia/process.json\ncore/\n", encoding="utf-8")
        (self.main / "app.txt").write_text("app\n", encoding="utf-8")
        remote = self.base / "remote.git"
        git(self.base, "init", "-q", "--bare", str(remote))
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "init"),
                     ("remote", "add", "origin", str(remote)), ("push", "-q", "-u", "origin", "main")):
            assert git(self.main, *args).returncode == 0, args
        self.cloud = self.base / "nuvem"
        assert git(self.base, "clone", "-q", str(remote), str(self.cloud)).returncode == 0
        assert git(self.cloud, "checkout", "-q", "-b", BRANCH, "origin/main").returncode == 0
        self.cloud_head = self.cloud_push("app da nuvem\n")
        self.fixture = self.base / "gh.json"
        self.worktree = self.base / "app-worktrees" / "d001"
        self.label(CLOUD_BODY, self.cloud_head, {self.cloud_head: GREEN})
        self.ok("feature", "Feito na nuvem")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_process(self) -> None:
        (self.main / ".guia" / "process.json").write_text(json.dumps(self.process), encoding="utf-8")

    def cloud_push(self, content: str) -> str:
        """A nuvem commita e empurra; devolve o head novo."""
        (self.cloud / "app.txt").write_text(content, encoding="utf-8")
        for args in (("commit", "-q", "-am", "nuvem"), ("push", "-q", "origin", BRANCH)):
            assert git(self.cloud, *args).returncode == 0, args
        return git(self.cloud, "rev-parse", "HEAD").stdout.strip()

    def label(self, body: str, head: str, runs: dict[str, list[dict[str, Any]]]) -> None:
        """O fixture do `gh`: o PR #7 no `head`, com o corpo e as check runs por SHA."""
        url = "https://example.invalid/pull/7"
        data: dict[str, Any] = {"__auth__": True, "__labeled__": [
            {"number": 7, "title": "feito na nuvem", "headRefName": BRANCH, "headRefOid": head, "url": url,
             "body": body},
            {"number": 8, "title": "sem demanda", "headRefName": "feature-solta", "headRefOid": "f" * 40},
        ]}
        for sha, sha_runs in runs.items():
            data[f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs?per_page=100"] = {"check_runs": sha_runs}
        self.fixture.write_text(json.dumps(data), encoding="utf-8")
        prs = self._prs() or [{"number": 7, "url": url, "headRef": BRANCH, "title": "feito na nuvem",
                               "state": "OPEN", "mergeState": "CLEAN", "checks": "pass", "body": body}]
        prs[0].update(head=head, patchIds={head: "p"})
        self._prs_file().write_text(json.dumps(prs), encoding="utf-8")

    def set_pr_head(self, head: str) -> None:
        prs = self._prs()
        prs[0]["head"] = head
        self._prs_file().write_text(json.dumps(prs), encoding="utf-8")

    def _prs_file(self) -> Path:
        return Path(str(self.fixture) + ".prs.json")

    def _prs(self) -> list[dict[str, Any]]:
        path = self._prs_file()
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    def run_guia(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.main / "core" / "src" / "guia.py"), *args],
            cwd=cwd or self.main, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GUIA_GH_FIXTURE": str(self.fixture)},
        )

    def ok(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        result = self.run_guia(*args, cwd=cwd)
        assert result.returncode == 0, f"{args}: {result.stdout}{result.stderr}"
        return result

    def task(self) -> dict[str, Any]:
        return json.loads((self.main / ".guia" / "tasks.json").read_text(encoding="utf-8"))["tasks"][0]

    def pr_body(self) -> str:
        return self._prs()[0]["body"]

    def gate_ran(self) -> bool:
        return (self.main / ".guia" / "gate-passed.json").exists()

    def audit(self) -> None:
        report = self.base / "auditoria.md"
        report.write_text("Sem achados.\n", encoding="utf-8")
        self.ok("audit", "D-001", "--report", str(report), "--approve", cwd=self.worktree)

    def imported_and_audited(self) -> None:
        self.ok("queue", "import")
        self.ok("worktree", "add", "D-001")
        self.audit()


__all__ = ["BRANCH", "CLOUD_BODY", "GREEN", "CloudPrSandbox", "git"]
