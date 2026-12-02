"""Quais checks da main congelam a fila (D-216).

O CI do PR prova o PR; o da main prova a combinacao (D-128) - e vermelho la
congela a fila. Mas "qualquer run vermelho no commit" pegava o que nao e da
combinacao: no gerador-cortes (0.12.0) a fila congelou por um `Dependabot
Updates` vermelho (job dinamico do GitHub, nem check exigido nem CI do
projeto) e por advisory npm novo numa dependencia que ninguem tocou. Agora so
congela o que o projeto disse que importa - `delivery.queue.freezeOn`:

- `"required"` (padrao): os checks obrigatorios da protecao da base (branch
  protection e rulesets). Sem protecao legivel, os runs disparados pelo `push`
  do merge - fora ficam os dinamicos (`Dependabot Updates`, CodeQL padrao),
  os agendados e os manuais, que nao foram disparados pela combinacao.
- lista de nomes: so esses (nome do workflow ou do check/job).
- `"all"`: qualquer run do commit (o comportamento anterior).

Obrigatorio que nao reporta no commit da main (ex.: o status da auditoria, que
so existe no head do PR) conta como pendente enquanto o CI do push roda e e
ignorado depois; se nenhum reportar, valem os runs do push.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from _github import (
    FIXTURE_ENV,
    CiReading,
    gh_commit_check_runs,
    gh_commit_runs,
    gh_required_contexts,
    read_commit_runs,
)

FREEZE_REQUIRED, FREEZE_ALL, FREEZE_NAMES = "required", "all", "names"
PUSH_EVENT = "push"


def freeze_scope(queue_cfg: dict[str, Any] | None) -> tuple[str, list[str]]:
    """(`required`|`all`|`names`, nomes) de `delivery.queue.freezeOn`, validado.

    Valor desconhecido recusa, como o `requiredChecks` (D-201): num portao,
    um erro de digitacao nao escolhe comportamento em silencio.
    """
    value = (queue_cfg or {}).get("freezeOn")
    if value is None:
        return FREEZE_REQUIRED, []
    if isinstance(value, list) and value and all(isinstance(n, str) and n.strip() for n in value):
        return FREEZE_NAMES, [n.strip() for n in value]
    if value in (FREEZE_REQUIRED, FREEZE_ALL):
        return value, []
    raise SystemExit(f"delivery.queue.freezeOn: valor desconhecido {value!r}. "
                     'Aceitos: "required" | "all" | lista de nomes de checks.')


def _push_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs disparados pelo push do merge (sem `event` = roteiro antigo = push)."""
    return [run for run in runs if (run.get("event") or PUSH_EVENT) == PUSH_EVENT]


def _pick(wanted: list[str], signals: list[dict[str, Any]], push: list[dict[str, Any]],
          label: str) -> tuple[list[dict[str, Any]], str]:
    picked = [s for s in signals if s.get("name") in set(wanted)]
    reported = {s.get("name") for s in picked}
    missing = [name for name in wanted if name not in reported]
    push_running = any(run.get("status") != "completed" for run in push)
    if missing and push_running:
        # Ainda pode chegar: pendente, nunca verde por falta de quem reporte.
        picked += [{"name": name, "status": "queued", "conclusion": None} for name in missing]
    if not picked:
        return push, f"{label}: nenhum reportou no commit; julgado pelos runs do push"
    note = f"{label}" + (f" (sem reporte, ignorados: {', '.join(missing)})" if missing and not push_running else "")
    return picked, note


def select_signals(scope: str, names: list[str], runs: list[dict[str, Any]],
                   check_runs: list[dict[str, Any]], required: list[str] | None) -> tuple[list[dict[str, Any]], str]:
    """O que julga a main neste escopo, e a frase de qual regra valeu (para o log)."""
    push = _push_runs(runs)
    if scope == FREEZE_ALL:
        return runs, "freezeOn=all: todos os runs do commit"
    if scope == FREEZE_NAMES:
        return _pick(names, runs + check_runs, push, f"checks configurados ({', '.join(names)})")
    if required:
        return _pick(required, check_runs, push, f"checks obrigatorios ({', '.join(required)})")
    ignored = sorted({f"{run.get('name')} ({run.get('event')})" for run in runs if run not in push})
    note = "sem checks obrigatorios legiveis: julgado pelos runs do push"
    return push, note + (f"; fora: {', '.join(ignored)}" if ignored else "")


def commit_ci(cwd: Path, sha: str, timeout_seconds: float, queue_cfg: dict[str, Any] | None,
              base: str, poll_seconds: float = 30.0) -> CiReading:
    """Veredito da main no `sha` pelo escopo de `freezeOn`, esperando ate o prazo."""
    scope, names = freeze_scope(queue_cfg)
    required = gh_required_contexts(cwd, base) if scope == FREEZE_REQUIRED else None
    deadline = time.monotonic() + timeout_seconds
    while True:
        runs = gh_commit_runs(cwd, sha)
        checks = gh_commit_check_runs(cwd, sha) if scope != FREEZE_ALL else []
        selected, note = select_signals(scope, names, runs, checks, required)
        reading = read_commit_runs(selected)
        reading = reading._replace(detail=f"{note} - {reading.detail}")
        if reading.verdict in ("pass", "fail") or os.environ.get(FIXTURE_ENV) or time.monotonic() > deadline:
            return reading
        time.sleep(min(poll_seconds, max(deadline - time.monotonic(), 0.0)))


__all__ = ["FREEZE_ALL", "FREEZE_NAMES", "FREEZE_REQUIRED", "commit_ci", "freeze_scope", "select_signals"]
