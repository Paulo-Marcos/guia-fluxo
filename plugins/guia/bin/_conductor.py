"""O condutor (D-152, epico E-009): o proximo passo da demanda, decidido pelo motor.

Depois do `ready`, o nivel de autonomia conduz a demanda ate onde pode. Quem
decide o passo e o motor - o agente executa o que `guia next` manda e repete
ate ouvir `stop` ou `done`, sem improvisar o fluxo. As regras do Guia
(auditoria no head atual, alwaysHuman, R7, o nivel) ficam aqui, testadas:

    manual  ready e para
    pr      + ship + auditoria
    queue   + entra na fila (aprovada se nada e sensivel)
    pilot   + idem - a fila (queue run) integra, limpa e fecha quando a R7 deixa

O chat vai ate o `queue add` e encerra: integrar e da fila, um processo a
parte. `stop` sempre vem com o motivo e com quem destrava (dono, agente, fila).
"""

from __future__ import annotations

from typing import Any

from _artifacts import artifacts_dir
from _autonomy import effective_level, rank
from _constants import (
    DELIVERY_MODE_DIRECT,
    DELIVERY_MODE_PR,
    STATUS_AWAITING_VALIDATION,
    STATUS_AWAITING_VALIDATION_ACCENTED,
    STATUS_IN_DEVELOPMENT,
    STATUS_IN_PR,
    STATUS_IN_QUEUE,
    STATUS_INTEGRATED,
)
from _lease import describe_executor, executor_status
from _merge_queue import STATE_CONFLICT, find, load
from _external_pr import is_cloud_pr, stale_message
from _ship import QUEUE_DIR
from _task_view import briefing_required, needs_briefing
from _tasks import chat_warning

STEP_BRIEF = "brief"
STEP_READY, STEP_SHIP, STEP_AUDIT = "ready", "ship", "audit"
STEP_QUEUE_ADD = "queue-add"
STEP_STOP, STEP_DONE = "stop", "done"
_AWAITING = (STATUS_AWAITING_VALIDATION, STATUS_AWAITING_VALIDATION_ACCENTED)


def _step(step: str, why: str, level: str, owner: str | None = None) -> dict[str, Any]:
    return {"step": step, "why": why, "level": level, "owner": owner}


def _stop(why: str, level: str, owner: str = "dono") -> dict[str, Any]:
    return _step(STEP_STOP, why, level, owner)


def _after_ready(task: dict[str, Any], level: str, mode: str) -> dict[str, Any]:
    if mode != DELIVERY_MODE_PR:
        return _stop("modo direct: sem PR - valide e decida o finish", level)
    if rank(level) < rank("pr"):
        return _stop("nivel manual: valide e decida o finish", level)
    from _legacy_ready import legacy_ready  # D-180: lido so aqui, apos o ready

    first_pr = legacy_ready(task)
    if first_pr:
        return _stop(f"legado: ready antes do primeiro PR do projeto ({first_pr[:10]}), o codigo ja entrou direto "
                     "na base - valide e decida o finish ou o cancel", level)
    return _step(STEP_SHIP, "pronta: portao, push e PR", level)


def _in_pr(task: dict[str, Any], level: str) -> dict[str, Any]:
    pr, audit = task.get("pr") or {}, task.get("audit") or {}
    if audit.get("auditedSha") != pr.get("head"):
        return _step(STEP_AUDIT, "o head do PR ainda nao foi auditado", level)
    if audit.get("result") != "approved":
        return _stop("auditoria reprovou: corrija os achados na branch e rode o ship", level, "agente")
    if is_cloud_pr(task) and not (QUEUE_DIR / f"{task['id']}.msg").is_file():
        # D-214: PR da nuvem auditado - o ship roda o portao e grava a mensagem de squash (o corpo fica).
        return _step(STEP_SHIP, "auditada, mas sem a mensagem de squash: o ship roda o portao e a grava", level)
    if stale_message(task, pr.get("head")):
        return _step(STEP_SHIP, "commit novo da nuvem depois do ship: a mensagem de squash e de outro head", level)
    if rank(level) < rank("queue"):
        return _stop("nivel pr: entrar na fila e do dono (queue add + approve)", level)
    return _step(STEP_QUEUE_ADD, "auditada no head atual", level)


def _conflict(task: dict[str, Any], item: dict[str, Any], level: str) -> dict[str, Any]:
    """D-197: o item em conflict espera o gerente - a aprovacao antiga nao vale ate o queue add."""
    if (task.get("audit") or {}).get("auditedSha") == item.get("auditedSha"):
        return _stop(f"conflito na fila ({item.get('conflictReason')}): rebase na base, portao, ship, auditoria "
                     "do delta e queue add (queue-control run, passo 3)", level, "gerente da fila")
    return _in_pr(task, level)  # delta ja auditado: o mesmo trilho do Em PR (audit no head atual -> queue add)


def _in_queue(task: dict[str, Any], level: str, config: dict[str, Any]) -> dict[str, Any]:
    item = find(load(), task["id"])
    if item is None:
        return _stop("status Na fila, mas fora da fila: rode `guia queue` e confira", level)
    if item.get("state") == STATE_CONFLICT:
        return _conflict(task, item, level)
    if item.get("enqueuedBy") == "cloud-label" and not item.get("auditedSha"):
        return _in_pr(task, level)  # D-214: item do import antigo - audit, ship e o queue add o completa
    if not item.get("approval"):
        reason = item.get("humanReason") or "sem aprovacao de merge"
        return _stop(f"aguarda o approve do dono ({reason})", level)
    if level == "pilot":
        return _stop(f"na fila e aprovada; {_pilot_executor(task, config)}", level, "fila")
    # D-176: o chat sabe se ha executor vivo - com ele, o queue add e o fim.
    return _stop(f"na fila e aprovada; {describe_executor(config)}", level, "fila")


def _pilot_executor(task: dict[str, Any], config: dict[str, Any]) -> str:
    """D-204: no pilot o chat liga a fila (queue add / next) e acompanha ate integrar."""
    alive = executor_status(config)
    if alive:
        head = (f"executor ativo (pid {alive['pid']} em {alive['host']}, batimento ha {alive['age']}s): "
                "ele integra, limpa e fecha quando a R7 deixa - fim do chat")
    else:
        head = "sem executor ativo: `guia next` sobe um (o pilot autoriza, D-204)"
    return f"{head}; para levar o fechamento ao controlador, acompanhe com `guia next {task['id']}` ate Integrada"


def _integrated(task: dict[str, Any], level: str) -> dict[str, Any]:
    failed = [c for c in (task.get("autoFinish") or {}).get("checks") or [] if not c.get("ok")]
    if failed:
        why = "; ".join(f"{c['check']}: {c['evidence']}" for c in failed)
        return _stop(f"integrada; fechar e do dono ({why}){_tell_controller(task)}", level)
    return _stop(f"integrada; valide no uso e rode o finish{_tell_controller(task)}", level)


def _tell_controller(task: dict[str, Any]) -> str:
    """D-204: a sessao executora que acompanhou ate aqui leva o fechamento ao controlador."""
    chat = task.get("chat") or {}
    if chat.get("role") == "executor" and chat.get("controller"):
        return f" - avise o controlador ({chat['controller']}) que o finish e do dono"
    return ""


def next_step(task: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """O proximo passo da demanda segundo o estado, o nivel e a fila (com o chat dela, D-157)."""
    step = _next(task, config)
    step["chat"] = (task.get("chat") or {}).get("title")
    step["chatWarning"] = chat_warning(task)  # D-190
    return step


def _next(task: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    level = effective_level(task, config)
    status = task.get("status")
    if status == STATUS_IN_DEVELOPMENT:
        returned = (task.get("queue") or {}).get("returnReason")
        if returned:
            return _stop(f"devolvida pelo executor: {returned} - corrija e rode o ship", level, "agente")
        if needs_briefing(task, briefing_required(config)):  # D-205
            return _step(STEP_BRIEF, "explicar o plano ao dono antes de implementar", level, "agente")
        return _step(STEP_READY, "implementar e dar o ready", level, "agente")
    if status in _AWAITING:
        mode = (config.get("delivery") or {}).get("mode") or DELIVERY_MODE_DIRECT
        return _after_ready(task, level, mode)
    if status == STATUS_IN_PR:
        return _in_pr(task, level)
    if status == STATUS_IN_QUEUE:
        return _in_queue(task, level, config)
    if status == STATUS_INTEGRATED:
        return _integrated(task, level)
    return _step(STEP_DONE, f"status {status}: nada a conduzir", level)


_HOW = {
    STEP_BRIEF: "escreva o plano em linguagem acessivel (skill explica-como-professor), mostre ao dono "
                "e grave com `guia plan {id} --brief-file <arquivo>`",
    STEP_READY: "implemente e rode `guia ready {id} --file ... --request-test ...`",
    STEP_SHIP: "commite e rode `guia ship {id} --subject ... --body ...`",
    STEP_AUDIT: "rode `guia audit {id}`, audite com a skill anunciada e registre com "
                "`--report {artifacts}/auditoria.md --approve`",
    STEP_QUEUE_ADD: "rode `guia queue add {id}`",
}


def announce_next(task: dict[str, Any], config: dict[str, Any]) -> None:
    """D-176: toda etapa termina dizendo o proximo passo do condutor.

    O agente que chama o motor direto (sem o texto da skill ready) nao fica
    sem trilho: a saida de ready/ship/audit/queue add ja traz o `next`.
    """
    step = next_step(task, config)
    how = _HOW.get(step["step"])
    if how:
        # D-202: so a etapa que escreve arquivo (auditoria) cria a pasta.
        artifacts = artifacts_dir(task["id"]).as_posix() if "{artifacts}" in how else ""
        how = how.format(id=task["id"], artifacts=artifacts)
        print(f"PROXIMO PASSO: {step['step']} - {step['why']}: {how}. "
              f"Siga sem perguntar: o nivel {step['level']} ja autoriza "
              "(nunca `gh pr merge` nem `queue run`).")
    elif step["step"] == STEP_STOP:
        owner = f" (destrava: {step['owner']})" if step["owner"] else ""
        print(f"PROXIMO PASSO: pare - {step['why']}{owner}.")


__all__ = ["announce_next", "next_step"]
