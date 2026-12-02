"""PRs da nuvem para o PC pelo rotulo `guia:fila` (D-130, R5 Nuvem; D-214).

A sessao na nuvem nao alcanca o `.guia/` do PC: ela abre o PR e poe o
rotulo. Aqui o PR e GRAVADO NA DEMANDA (achada pela branch `d-NNN-*`), com
status `Em PR` e `pr.source = "cloud"` - nao entra na fila. Dali segue o
mesmo trilho de um PR aberto pelo PC: `audit --approve` (antes do ship: o
portao executa o codigo), `ship` (portao + mensagem de squash, mantendo o
corpo da nuvem) e `queue add`.

Por que nao na fila (D-214): o item importado chegava sem auditoria e sem
mensagem de squash, e o status `Na fila` fazia o `ship` recusar - o unico
comando que grava a mensagem. A fila so recebe o que o `queue add` confere.

So importa demanda ainda antes do PR. Demanda que ja passou do import (`Em PR`,
`Na fila`, `Integrada`...) fica como esta: o rotulo pode continuar no PR sem
desfazer o fluxo no meio.
"""

from __future__ import annotations

from typing import Any

from _clock import now_iso
from _constants import (
    ROOT,
    STATUS_AWAITING_VALIDATION,
    STATUS_AWAITING_VALIDATION_ACCENTED,
    STATUS_BACKLOG,
    STATUS_BLOCKED,
    STATUS_CANCELLED,
    STATUS_IN_DEVELOPMENT,
    STATUS_IN_PR,
    STATUS_PLANNED,
)
from _features_md import upsert_features_entry
from _github import gh_labeled_prs
from _external_pr import PR_SOURCE_CLOUD, parse_request_test_table
from _tasks import BRANCH_TASK_RE, find_task, save_task

CLOUD_LABEL = "guia:fila"
# A demanda nasce no PC antes do prompt da nuvem: em algum destes, o PR ainda nao foi visto.
IMPORTABLE_STATUSES = frozenset({
    STATUS_BACKLOG,
    STATUS_PLANNED,
    STATUS_IN_DEVELOPMENT,
    STATUS_AWAITING_VALIDATION,
    STATUS_AWAITING_VALIDATION_ACCENTED,
})
# Fora do trilho de proposito: alguem pausou ou encerrou a demanda com o PR aberto.
_ODD_STATUSES = frozenset({STATUS_BLOCKED, STATUS_CANCELLED})
NEXT_STEPS = ("no PC: guia worktree add D-NNN, audit --approve no head (o ship recusa antes dela: o portao executa o codigo; "
              "o import aceita a auditoria aprovada que o dono comentou no head vivo do PR, D-219), "
              "ship (portao + mensagem de squash, mantem o corpo da nuvem) e queue add; commit novo da nuvem: "
              "git -c core.hooksPath=NUL fetch origin e git -c core.hooksPath=NUL reset --hard origin/<branch> "
              "(sem o -c, pull/merge/reset rodam hook do PR antes da auditoria)")


def _task_for_branch(branch: str) -> dict[str, Any] | None:
    match = BRANCH_TASK_RE.match(branch or "")
    return find_task(f"{match.group(1).upper()}-{match.group(2)}") if match else None


def _skip_reason(task: dict[str, Any], pr: dict[str, Any]) -> str | None:
    """None = importar; "" = ja passou do import (silencio); texto = aviso."""
    status = task.get("status")
    recorded = (task.get("pr") or {}).get("number")
    if recorded == pr["number"]:
        return ""  # ja importado: o status pode ter voltado (ready), o PR gravado fica
    if recorded:
        return (f"PR #{pr['number']} ({pr['headRefName']}): {task['id']} ja tem o PR #{recorded} - "
                "nao importado; confira qual dos dois vale.")
    if status in IMPORTABLE_STATUSES:
        return None
    if status in _ODD_STATUSES:
        return f"PR #{pr['number']}: {task['id']} esta em '{status}' - nao importado."
    return ""


def record_cloud_pr(task: dict[str, Any], pr: dict[str, Any]) -> None:
    """Grava o PR da nuvem na demanda: `Em PR`, origem nuvem e, sem tabela na demanda, a do corpo."""
    task["pr"] = {
        "number": pr["number"],
        "url": pr.get("url"),
        "branch": pr["headRefName"],
        "head": pr["headRefOid"],
        "source": PR_SOURCE_CLOUD,
        "importedAt": now_iso(),
    }
    if not task.get("requestToTest"):
        table = parse_request_test_table(pr.get("body") or "")
        if table:
            task["requestToTest"] = table
    task["status"] = STATUS_IN_PR


def import_labeled() -> tuple[list[str], list[str]]:
    """(ids importados, avisos). Idempotente: demanda ja importada nao muda."""
    imported: list[str] = []
    warnings: list[str] = []
    for pr in gh_labeled_prs(ROOT, CLOUD_LABEL):
        task = _task_for_branch(pr["headRefName"])
        if task is None:
            warnings.append(
                f"PR #{pr['number']} ({pr['headRefName']}) tem o rotulo {CLOUD_LABEL}, mas a branch nao e de "
                "uma demanda conhecida (d-NNN-*): crie a demanda no PC e renomeie a branch."
            )
            continue
        reason = _skip_reason(task, pr)
        if reason is not None:
            if reason:
                warnings.append(reason)
            continue
        record_cloud_pr(task, pr)
        save_task(task)
        upsert_features_entry(task)
        imported.append(task["id"])
    return imported, warnings


__all__ = ["CLOUD_LABEL", "IMPORTABLE_STATUSES", "NEXT_STEPS", "import_labeled", "record_cloud_pr"]
