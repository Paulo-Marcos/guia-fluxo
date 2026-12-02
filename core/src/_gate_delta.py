"""Portao de delta no re-ship (D-215): o portao do projeto roda enxuto quando so mudou um pouco.

Medido no gerador-cortes (0.12.0): 9 de ~26 ships eram re-ships depois de um
achado de auditoria, e cada um rodava o portao COMPLETO (~19 min) para provar
uma correcao de 25 linhas. O plugin nao sabe rodar o portao de outro projeto
pela metade - quem sabe e o projeto. O plugin decide o modo e entrega o
contexto pelo ambiente; o projeto le e escolhe o que rodar:

- `GUIA_GATE_MODE`: `delta` ou `full`.
- `GUIA_GATE_BASE`: o ultimo head desta demanda que passou o portao COMPLETO
  (`.guia/gate-passed.json`); vazio quando nao ha.
- `GUIA_GATE_REASON`: por que o modo e `full` (texto livre, so para o log).

O portao do projeto decide SO por `GUIA_GATE_MODE`: a base vem preenchida
tambem no `full` (quando ha passagem anterior), e modo ausente ou desconhecido
vale `full` - quem roda o portao sem o Guia (CI, terminal) roda completo.

`delta` so quando TUDO vale: a demanda ja foi enviada (o primeiro ship e
sempre completo), existe passagem completa dela que e ancestral do HEAD, a
base do PR nao mudou desde essa passagem, e o delta e pequeno pela mesma regua
da reauditoria (D-207/D-211, `_audit_delta`): caminho sensivel, binario,
`[unlock:]` novo, delta grande ou mais da metade do PR forcam `full`. O CI do
PR continua o juiz completo do merge: o delta so encurta o portao local.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from _audit_delta import Unmeasurable, full_delta_reason, measure_delta
from _gate import MODE_DELTA, MODE_FULL, full_passes, gate_commands, gate_delta_commands
from _git_ops import git_output

GATE_MODE_ENV = "GUIA_GATE_MODE"
GATE_BASE_ENV = "GUIA_GATE_BASE"
GATE_REASON_ENV = "GUIA_GATE_REASON"


def _is_ancestor(root: Path, older: str, newer: str) -> bool:
    return git_output(root, "merge-base", "--is-ancestor", older, newer) is not None


def merge_base(root: Path, base_branch: str, rev: str = "HEAD") -> str | None:
    return git_output(root, "merge-base", rev, f"origin/{base_branch}") or None


def last_full_pass(root: Path, commands: list[str], task_id: str, base_branch: str) -> dict[str, Any] | None:
    """A passagem completa mais nova DESTA demanda que esta no historico do HEAD.

    Registro sem `task` (anterior a D-215) vale quando o head e da branch:
    ancestral do HEAD e fora da base. Head que saiu do historico (rebase,
    amend) nao serve: o que ele provou nao e mais o que esta aqui.
    """
    for entry in full_passes(commands):
        head = entry.get("head")
        if not head or entry.get("task") not in (None, task_id):
            continue
        if not _is_ancestor(root, head, "HEAD"):
            continue
        if entry.get("task") is None and _is_ancestor(root, head, f"origin/{base_branch}"):
            continue
        return entry
    return None


def _full(plan: dict[str, Any], reason: str) -> dict[str, Any]:
    return {**plan, "mode": MODE_FULL, "reason": reason}


def gate_plan(root: Path, config: dict[str, Any], task: dict[str, Any], base_branch: str,
              force_full: bool = False) -> dict[str, Any]:
    """Modo do portao deste ship: `{mode, base, reason, commands, lines?, files?}`.

    `base` e o head da ultima passagem completa da demanda (ou "" sem ela) e
    vai para o portao nos dois modos. `commands` no delta e o `gate.delta`
    quando o projeto tem um; senao o proprio `gate.full`, que le o modo pelo env.
    """
    full = gate_commands(config)
    last = last_full_pass(root, full, task["id"], base_branch)
    plan: dict[str, Any] = {"mode": MODE_FULL, "base": (last or {}).get("head") or "", "commands": full,
                            "reason": None}
    if force_full:
        return _full(plan, "--full-gate pedido")
    if not (task.get("pr") or {}).get("head"):
        return _full(plan, "primeiro ship da demanda")
    if not last:
        return _full(plan, "nenhuma passagem completa desta demanda no historico do HEAD")
    head = git_output(root, "rev-parse", "HEAD") or ""
    old_base = last.get("base") or merge_base(root, base_branch, last["head"])
    new_base = merge_base(root, base_branch)
    if not (head and old_base and new_base):
        return _full(plan, "sem a base do PR para medir o delta")
    if old_base != new_base:
        return _full(plan, "a base do PR mudou desde a ultima passagem completa (rebase/merge da base)")
    try:
        measure = measure_delta(root, (old_base, last["head"]), (new_base, head), config)
    except Unmeasurable as exc:
        return _full(plan, f"a medida do delta nao entendeu o diff ({exc})")
    plan.update(lines=measure["lines"], files=measure["files"])
    reason = full_delta_reason(measure, config)
    if reason:
        return _full(plan, reason)
    return {**plan, "mode": MODE_DELTA, "commands": gate_delta_commands(config) or full}


def gate_env(plan: dict[str, Any]) -> dict[str, str]:
    """O contrato com o portao do projeto: sempre os tres nomes, nos dois modos."""
    return {GATE_MODE_ENV: plan["mode"], GATE_BASE_ENV: plan.get("base") or "",
            GATE_REASON_ENV: plan.get("reason") or ""}


def describe_plan(plan: dict[str, Any]) -> str:
    if plan["mode"] == MODE_DELTA:
        return (f"portao em modo DELTA desde {plan['base'][:12]} ({plan.get('lines', 0)} linhas em "
                f"{len(plan.get('files') or [])} arquivo(s)); o CI do PR segue juiz completo")
    return f"portao em modo COMPLETO: {plan.get('reason')}"


__all__ = [
    "GATE_BASE_ENV",
    "GATE_MODE_ENV",
    "GATE_REASON_ENV",
    "describe_plan",
    "gate_env",
    "gate_plan",
    "last_full_pass",
    "merge_base",
]
