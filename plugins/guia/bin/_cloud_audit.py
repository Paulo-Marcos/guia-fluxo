"""O `queue import` adota a auditoria aprovada no PR da nuvem (D-219).

A sessao na nuvem audita o PR e o dono comenta o relatorio com o marcador
`<!-- auditoria-aprovada sha=<head> -->` - o mesmo que o `guia audit --approve`
escreve e que o `auditoria.yml` transforma em status. Antes, so o `guia audit`
rodado no PC gravava a auditoria na demanda; agora o import le o comentario e
grava `auditedSha`/`auditedBase`/`auditedPatchId` como se o audit tivesse
rodado aqui.

Vale o comentario que passa pela mesma regra do `auditoria.yml`: autor com
`author_association == OWNER` e conta de pessoa (`user.type == User`, nunca
bot ou app), com o marcador do head VIVO do PR. Marcador de outra conta ou de
outro SHA nao vale; commit novo depois do marcador pede marcador novo (o head
vivo muda e o marcador antigo deixa de casar). O patch-id vem do proprio git,
pelo fetch do `refs/pull/<N>/head` - nada do PR e executado.
"""

from __future__ import annotations

from typing import Any

from _audit import RESULT_APPROVED, marker, report_findings
from _audit_delta import MODE_FULL
from _clock import now_iso
from _cloud_import import CLOUD_LABEL
from _constants import DELIVERY_BASE_BRANCH_DEFAULT, ROOT, STATUS_IN_PR
from _external_pr import is_cloud_pr
from _git_ops import git_output
from _github import gh_labeled_prs, gh_pr_comments, pr_patch_id
from _tasks import BRANCH_TASK_RE, find_task, save_task

VIA_PR_COMMENT = "pr-comment"
OWNER = "OWNER"
PERSON = "User"


def _approving(comments: list[dict[str, Any]], head: str) -> tuple[dict[str, Any] | None, list[str]]:
    """O comentario do dono com o marcador do head (o mais novo) e por que os outros com o marcador nao valem."""
    wanted = marker(head)
    valid, refused = None, []
    for comment in comments:
        if wanted not in (comment.get("body") or ""):
            continue
        user = comment.get("user") or {}
        if comment.get("author_association") == OWNER and user.get("type") == PERSON:
            valid = comment
        else:
            refused.append(f"{user.get('login') or '?'} ({comment.get('author_association') or 'sem associacao'}, "
                           f"{user.get('type') or 'tipo desconhecido'})")
    return valid, refused


def adopt(task: dict[str, Any], pr: dict[str, Any], config: dict[str, Any]) -> tuple[bool, str | None]:
    """Grava a auditoria do comentario do dono no head vivo: (adotou, linha para o log ou None)."""
    head = pr.get("headRefOid")
    audit = task.get("audit") or {}
    if not head or (audit.get("result") == RESULT_APPROVED and audit.get("auditedSha") == head):
        return False, None
    comment, refused = _approving(gh_pr_comments(ROOT, pr["number"]), head)
    if comment is None:
        if refused:
            return False, (f"{task['id']}: marcador de auditoria do head {head[:12]} por {', '.join(refused)} nao "
                           "vale - so o comentario do dono (OWNER, conta de pessoa) aprova.")
        return False, None
    base_branch = (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    patch = pr_patch_id(ROOT, pr["number"], head, base_branch)
    if not patch:
        return False, (f"{task['id']}: auditoria aprovada no PR #{pr['number']}, mas o patch-id do head {head[:12]} "
                       "nao saiu (fetch do PR falhou?) - nao adotada; o executor nao carregaria a auditoria sem ele.")
    task["audit"] = {
        "result": RESULT_APPROVED,
        "auditedSha": head,
        "auditedBase": git_output(ROOT, "merge-base", head, f"origin/{base_branch}"),
        "auditedPatchId": patch,
        "mode": MODE_FULL,
        "via": VIA_PR_COMMENT,
        "at": now_iso(),
        "findings": report_findings(comment.get("body") or ""),
        "comment": {"url": comment.get("html_url"), "by": (comment.get("user") or {}).get("login"),
                    "at": comment.get("created_at")},
    }
    return True, (f"{task['id']}: auditoria aprovada adotada do PR #{pr['number']} (comentario de "
                  f"{task['audit']['comment']['by']} no head {head[:12]}).")


def adopt_labeled(config: dict[str, Any]) -> list[str]:
    """Para cada PR da nuvem ja importado (`Em PR`), adota a auditoria do dono no head vivo."""
    notes: list[str] = []
    for pr in gh_labeled_prs(ROOT, CLOUD_LABEL):
        match = BRANCH_TASK_RE.match(pr.get("headRefName") or "")
        task = find_task(f"{match.group(1).upper()}-{match.group(2)}") if match else None
        if (task is None or not is_cloud_pr(task) or task.get("status") != STATUS_IN_PR
                or (task.get("pr") or {}).get("number") != pr["number"]):
            continue
        adopted, note = adopt(task, pr, config)
        if adopted:
            save_task(task)
        if note:
            notes.append(note)
    return notes


__all__ = ["VIA_PR_COMMENT", "adopt", "adopt_labeled"]
