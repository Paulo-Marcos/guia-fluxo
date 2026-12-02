"""O executor da fila (D-127, R5 + R8): integra um PR por vez, sem LLM.

Mecanica pura no motor - mecanica feita por agente erra de jeito novo a cada
vez. Um executor por repositorio (lease com batimento). Por item elegivel:

1. le o PR: mergeado por fora reconcilia; fechado devolve;
2. head x auditoria: patch-id igual carrega o marcador (R8), diferente devolve;
3. BEHIND -> update-branch --rebase; conflito devolve; head novo volta ao 2;
4. espera os checks exigidos: vermelho devolve; estouro do tempo deixa esperando;
5. merge --squash --match-head-commit com a mensagem da fila -> Integrada.

Devolver tira o item da fila, volta a demanda a `Em desenvolvimento` com o
motivo, e o executor segue: um PR problematico nao segura a fila.

D-216: a main vermelha so congela pelos checks de `delivery.queue.freezeOn`
(`_main_ci`). Congelada, a fila ainda integra o item `hotfix` - com o CI
verde no head rebaseado sobre a main vermelha - e descongela sozinha quando
a main volta ao verde. `queue pause`/`resume` seguem do dono.
"""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from typing import Any

from _audit import patch_id
from _auto_finish import sweep_integrated, try_auto_finish
from _chat_sync import pending_rename, rename_line
from _clock import now_iso
from _cloud_audit import adopt_labeled
from _cloud_import import NEXT_STEPS, import_labeled
from _constants import (
    DELIVERY_BASE_BRANCH_DEFAULT,
    ROOT,
    STATUS_IN_DEVELOPMENT,
    STATUS_INTEGRATED,
)
from _dependabot import close_incorporated, on_idle
from _git_ops import git_output
from _github import (
    CASE_REQUIRED,
    checks_policy,
    gh_branch_tip,
    gh_pr_behind,
    gh_pr_checks,
    gh_pr_comment,
    gh_pr_merge,
    gh_pr_merge_commit,
    gh_pr_state,
    gh_pr_update_branch,
    pr_patch_id,
)
from _lease import LEASE_FILE, LEASE_STALE_MINUTES_DEFAULT
from _lease import read_lease as _read_lease
from _main_ci import commit_ci, freeze_scope
from _merge_queue import PRIORITY_HOTFIX, STATE_CONFLICT, find, load, mutate, ordered
from _tasks import chat_hint, find_task, save_task
from _worktree import remove_worktree

# D-137: tudo importado no topo - o executor remove o worktree da demanda no
# meio da passada, e um import tardio rodando dali acharia o modulo sumido.

CI_TIMEOUT_MINUTES_DEFAULT = 40


class Returned(Exception):
    """O item volta ao autor com este motivo."""


class Conflict(Returned):
    """D-164: o PR conflita com a base, ou mudou depois da auditoria. Com
    `delivery.queue.conflicts = manager`, fica na fila para o gerente resolver
    em vez de voltar ao autor; com `return` (padrao), volta como sempre."""


CONFLICTS_MANAGER, CONFLICTS_RETURN = "manager", "return"


# --- lease -----------------------------------------------------------------


def acquire_lease(stale_minutes: float) -> None:
    LEASE_FILE.parent.mkdir(parents=True, exist_ok=True)
    me = {"pid": os.getpid(), "host": socket.gethostname(), "startedAt": now_iso(), "heartbeat": time.time()}
    while True:
        try:
            fd = os.open(LEASE_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = _read_lease() or {}
            age = time.time() - float(holder.get("heartbeat") or 0)
            if age < stale_minutes * 60:
                raise SystemExit(
                    f"Executor ja rodando: pid {holder.get('pid')} em {holder.get('host')} "
                    f"(batimento ha {age:.0f}s). Um executor por repositorio."
                )
            LEASE_FILE.unlink(missing_ok=True)
            continue
        os.write(fd, json.dumps(me).encode("utf-8"))
        os.close(fd)
        return


def heartbeat() -> None:
    lease = _read_lease()
    if lease and lease.get("pid") == os.getpid():
        lease["heartbeat"] = time.time()
        LEASE_FILE.write_text(json.dumps(lease), encoding="utf-8")


def release_lease() -> None:
    lease = _read_lease()
    if lease and lease.get("pid") == os.getpid():
        LEASE_FILE.unlink(missing_ok=True)


# --- passos ----------------------------------------------------------------


def _log(item_id: str, message: str) -> None:
    def append(data: dict[str, Any]) -> None:
        item = find(data, item_id)
        if item is not None:
            item.setdefault("log", []).append({"at": now_iso(), "msg": message})

    mutate(append)
    print(f"  {item_id}: {message}")


def _carry_or_return(item: dict[str, Any], head: str, base: str) -> None:
    """R8: head diferente do auditado so segue se o conteudo (patch-id) for o mesmo."""
    if head == item["auditedSha"]:
        return
    patch = pr_patch_id(ROOT, item["pr"], head, base)
    if not patch or patch != item.get("auditedPatchId"):
        raise Conflict(
            f"o PR mudou depois da auditoria (head {head[:12]}, patch-id diferente): "
            "auditoria de delta - `guia audit` mostra o range-diff do que mudou"
        )
    gh_pr_comment(ROOT, item["pr"], (
        f"Auditoria carregada pelo executor do Guia: rebase limpo, mesmo conteudo.\n"
        f"carry-from={item['auditedSha']} patch-id={patch}\n\n"
        f"<!-- auditoria-aprovada sha={head} -->\n"
    ))

    def update(data: dict[str, Any]) -> None:
        current = find(data, item["id"])
        if current is not None:
            current["auditedSha"] = head

    mutate(update)
    item["auditedSha"] = head
    _log(item["id"], f"auditoria carregada para {head[:12]} (patch-id {patch[:12]})")


def _merge_message(item: dict[str, Any]) -> tuple[str, str]:
    text = (ROOT / item["mergeMessageFile"]).read_text(encoding="utf-8")
    subject, _sep, body = text.partition("\n")
    return f"{subject.strip()} (#{item['pr']})", body.strip() + "\n"


MERGEABLE_STATES = frozenset({"CLEAN", "HAS_HOOKS", "UNSTABLE"})
POLL_SECONDS = 20.0


def integrate(item: dict[str, Any], base: str, ci_timeout_seconds: float,
              queue_cfg: dict[str, Any] | None = None, frozen: bool = False) -> str:
    """Leva um item ate o merge; devolve 'merged' ou 'waiting'. Levanta Returned.

    Checks verdes nao bastam: um status exigido que ainda nem existe (ex.: o
    da auditoria sendo gravado) nao aparece em `gh pr checks`. Quem diz que
    a protecao liberou e o `mergeStateStatus` do GitHub. `BLOCKED` ate o
    prazo nao e culpa do autor: o item fica esperando, nao e devolvido.

    D-201: o leitor de checks diz tambem **qual caso** encontrou (obrigatorios,
    sem politica, nenhum check, erro do `gh`) - e e isso que vai para o log,
    em vez de um `pending` mudo que escondia um repositorio sem protecao.

    D-216: com a fila congelada (`frozen`, so hotfix chega aqui), o head tem de
    conter a ponta da main vermelha: atras dela, a branch e rebaseada mesmo
    que a protecao nao exija branch atualizada - o CI que libera e o do head
    rebaseado, a prova de que o hotfix conserta a combinacao.
    """
    policy, no_checks = checks_policy(queue_cfg)
    deadline = time.monotonic() + ci_timeout_seconds
    updated = False
    noted = False
    on_tip = False  # D-216: hotfix na fila congelada ja conferido contra a ponta da main
    while True:
        heartbeat()
        state = gh_pr_state(ROOT, item["pr"])
        if state["state"] == "MERGED":
            return "merged"
        if state["state"] != "OPEN":
            raise Returned(f"PR #{item['pr']} esta {state['state']} sem merge")
        head = state["head"]
        _carry_or_return(item, head, base)
        if state["mergeState"] == "DIRTY":
            raise Conflict("conflito com a base: resolva na branch (rebase) e rode o ship")
        if state["mergeState"] == "BEHIND":
            new_head, error = gh_pr_update_branch(ROOT, item["pr"])
            if error:
                raise Conflict(f"conflito ao atualizar a branch: {error}")
            _log(item["id"], f"branch atualizada: {head[:12]} -> {new_head[:12]}")
            updated = True
            continue
        if frozen and not on_tip:
            behind = gh_pr_behind(ROOT, item["pr"], head, base)
            if behind is None:
                _log(item["id"], "fila congelada: nao deu para conferir se o hotfix contem a ponta da main "
                                 "(compare do GitHub falhou); fica esperando")
                return "waiting"
            on_tip = True
            if behind:
                new_head, error = gh_pr_update_branch(ROOT, item["pr"])
                if error:
                    raise Conflict(f"conflito ao rebasear o hotfix na main vermelha: {error}")
                _log(item["id"], f"hotfix rebaseado na main vermelha: {head[:12]} -> {new_head[:12]}")
                updated = True
                continue
        remaining = max(deadline - time.monotonic(), 0.0)
        checks = gh_pr_checks(ROOT, item["pr"], remaining, policy=policy, no_checks=no_checks)
        if checks.verdict == "fail":
            if updated:
                # D-169: o rebase passou, mas o CI reprovou - conflito que o git nao ve
                # (arquivo gerado defasado, contrato que a main mudou). E do gerente.
                raise Conflict(f"check vermelho depois da atualizacao da fila: {', '.join(checks.failing)} - "
                               "rebase, regenere o que e gerado e rode o portao")
            raise Returned(f"check vermelho: {', '.join(checks.failing)}")
        if checks.verdict == "pass" and state["mergeState"] in MERGEABLE_STATES:
            if checks.case != CASE_REQUIRED and not noted:
                # Merge liberado por algo que nao e a politica de obrigatorios:
                # fica escrito na fila, uma vez, qual caso foi.
                _log(item["id"], f"checks: {checks.detail}")
                noted = True
            subject, body = _merge_message(item)
            error = gh_pr_merge(ROOT, item["pr"], head, subject, body)
            if error is None:
                item["mergedHead"] = head
                return "merged"
            _log(item["id"], f"merge ainda recusado: {error.splitlines()[0]}")
        if time.monotonic() >= deadline:
            _log(item["id"], f"protecao ainda nao liberou no prazo (estado {state['mergeState']}, "
                             f"checks: {checks.detail}); fica esperando")
            return "waiting"
        time.sleep(min(POLL_SECONDS, max(deadline - time.monotonic(), 0.0)))


def _finish_item(item: dict[str, Any], outcome: str, reason: str | None = None) -> None:
    def drop(data: dict[str, Any]) -> None:
        current = find(data, item["id"])
        if current is not None:
            data["items"].remove(current)
            data.setdefault("history", []).append({**current, "state": outcome, "closedAt": now_iso(), "reason": reason})

    mutate(drop)
    task = find_task(item["id"])
    if task is None:
        return
    if outcome == "merged":
        task["status"] = STATUS_INTEGRATED
        task.setdefault("pr", {})["mergedAt"] = now_iso()
        print(f"{item['id']}: integrada (PR #{item['pr']}).")
    else:
        task["status"] = STATUS_IN_DEVELOPMENT
        queue = task.setdefault("queue", {})
        queue.update(returnReason=reason, returnedAt=now_iso())
        queue["returnCount"] = queue.get("returnCount", 0) + 1
        print(f"{item['id']}: DEVOLVIDA - {reason}{chat_hint(task)}")
    save_task(task)


def _hold_conflict(item: dict[str, Any], reason: str) -> None:
    """D-164: o item fica na fila em `conflict`, com o motivo; o executor segue."""
    def mark(data: dict[str, Any]) -> None:
        current = find(data, item["id"])
        if current is not None:
            current.update(state=STATE_CONFLICT, conflictReason=reason, conflictAt=now_iso())

    mutate(mark)
    print(f"{item['id']}: CONFLITO - {reason} - fica na fila para o gerente (queue-control run).")


def _cleanup_worktree(item_id: str) -> None:
    """Protocolo seguro da D-113: desfaz juncoes, recusa link restante, sem --force."""
    task = find_task(item_id)
    worktree = (task or {}).get("worktree") or {}
    if not worktree.get("created"):
        return
    try:
        remove_worktree(task)
    except SystemExit as reason:
        print(f"  {item_id}: worktree mantido ({worktree.get('path')}): {reason}")
        return
    save_task(task)
    print(f"  {item_id}: worktree removido ({worktree.get('path')}).")


def _delete_local_branch(item: dict[str, Any], base: str) -> None:
    """D-156 (absorve a D-131): a branch local da demanda sai junto com o worktree.

    So quando ela nao guarda nada que nao entrou: a ponta e o head integrado,
    ou tem o mesmo conteudo (patch-id) do auditado - o caso de depois de um
    rebase pelo executor, quando a ponta local e o head antigo. Divergiu, fica.
    """
    branch = item.get("branch")
    tip = git_output(ROOT, "rev-parse", "--verify", "-q", f"refs/heads/{branch}") if branch else None
    if not tip:
        return
    same = tip == item.get("auditedSha") or (
        bool(item.get("auditedPatchId")) and patch_id(ROOT, f"origin/{base}", tip) == item["auditedPatchId"]
    )
    if not same:
        print(f"  {item['id']}: branch local {branch} mantida - tem conteudo que nao entrou ({tip[:12]}).")
        return
    if git_output(ROOT, "branch", "-D", branch) is None:
        print(f"  {item['id']}: branch local {branch} mantida - o git recusou (em uso?).")
        return
    print(f"  {item['id']}: branch local {branch} apagada (ja integrada).")


def _update_main_tree() -> None:
    """Principal limpa: pull --ff-only; suja: so fetch - nunca pisa no trabalho do dono."""
    dirty = git_output(ROOT, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        git_output(ROOT, "fetch", "-q", "origin")
        print("  arvore principal suja: so fetch (rode `git pull --ff-only` quando ela estiver limpa).")
        return
    if git_output(ROOT, "pull", "-q", "--ff-only") is None:
        print("  pull --ff-only da arvore principal falhou: confira a branch local.")
        return
    print("  arvore principal atualizada (pull --ff-only).")


FROZEN_BY_MAIN_CI = "main-ci"


def _freeze(sha: str, reason: str, failing: list[str]) -> None:
    def freeze(data: dict[str, Any]) -> None:
        data["frozenReason"] = reason
        data["frozen"] = {"by": FROZEN_BY_MAIN_CI, "sha": sha, "checks": failing, "at": now_iso()}

    mutate(freeze)
    print(f"  FILA CONGELADA: {reason}. Integra so `--priority hotfix` (CI verde no head rebaseado); "
          "descongela sozinha quando a main ficar verde, ou o dono roda `guia queue resume`.")


def _thaw(sha: str, detail: str) -> None:
    """Descongela o que a main vermelha congelou; pausa do dono nao e tocada."""
    def thaw(data: dict[str, Any]) -> bool:
        if (data.get("frozen") or {}).get("by") != FROZEN_BY_MAIN_CI:
            return False
        data["frozenReason"] = None
        data["frozen"] = None
        return True

    if mutate(thaw):
        print(f"  FILA DESCONGELADA: main verde em {sha[:12]} ({detail}).")


def _thaw_hint(data: dict[str, Any]) -> str:
    """Congelamento da D-216 sai sozinho; o anterior a ela (sem `frozen`) so com o dono."""
    if (data.get("frozen") or {}).get("by") == FROZEN_BY_MAIN_CI:
        return "descongela sozinha quando a main ficar verde"
    return "congelamento anterior a D-216: so sai com `guia queue resume` do dono"


def _thaw_if_main_green(config: dict[str, Any], data: dict[str, Any]) -> bool:
    """Congelada pela main: a ponta da base voltou ao verde (fix direto, run refeito)? Descongela."""
    if (data.get("frozen") or {}).get("by") != FROZEN_BY_MAIN_CI:
        return False
    delivery = config.get("delivery") or {}
    base = delivery.get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    tip = gh_branch_tip(ROOT, base)
    if not tip:
        return False
    ci = commit_ci(ROOT, tip, 0, delivery.get("queue") or {}, base)
    if ci.verdict != "pass":
        return False
    _thaw(tip, ci.detail)
    return True


def _watch_main_ci(item: dict[str, Any], ci_timeout_seconds: float,
                   config: dict[str, Any] | None = None) -> tuple[str | None, str | None]:
    """O CI do PR prova o PR; o da main prova a combinacao. Vermelho congela.

    D-216: so os checks de `delivery.queue.freezeOn` (`_main_ci`); verde
    descongela a fila que a main vermelha tinha congelado (o hotfix que
    consertou). Devolve (sha do squash, veredito) para a R7 (D-135).
    """
    sha = gh_pr_merge_commit(ROOT, item["pr"])
    if not sha:
        print(f"  {item['id']}: commit do squash nao encontrado; CI da main nao acompanhado.")
        return None, None
    delivery = (config or {}).get("delivery") or {}
    base = delivery.get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    ci = commit_ci(ROOT, sha, ci_timeout_seconds, delivery.get("queue") or {}, base)
    if ci.verdict == "fail":
        _freeze(sha, f"main vermelha em {sha[:12]} depois do PR #{item['pr']} ({', '.join(ci.failing)})", ci.failing)
    elif ci.verdict == "pending":
        # D-201: ausencia de prova nao e prova de falha - a fila segue e o
        # motivo real (run cancelado, run rodando) vai no texto.
        print(f"  {item['id']}: CI da main em {sha[:12]} sem veredito ({ci.detail}); acompanhe.")
    else:
        print(f"  {item['id']}: CI da main verde em {sha[:12]} ({ci.detail}).")
        _thaw(sha, ci.detail)
    return sha, ci.verdict


def _close_dependabot_prs(item_id: str) -> None:
    """D-129: lote do Dependabot integrado fecha os PRs do bot incorporados."""
    task = find_task(item_id)
    if task and task.get("dependabot"):
        closed = close_incorporated(task)
        print(f"  {item_id}: PRs do Dependabot fechados: {', '.join(f'#{n}' for n in closed) or 'nenhum'}.")


def _auto_finish(item: dict[str, Any], config: dict[str, Any], sha: str | None, verdict: str | None) -> None:
    """D-135 (R7): no pilot, fecha a demanda quando todas as condicoes valem."""
    task = find_task(item["id"])
    if task is None:
        return
    checks = try_auto_finish(task, item, config, verdict, sha)
    if checks is None:
        return
    if task.get("finish", {}).get("mode") == "auto":
        print(f"  {item['id']}: fechada pelo pilot (R7) como {task['status']}.")
        return
    failed = "; ".join(f"{c['check']}: {c['evidence']}" for c in checks if not c["ok"])
    print(f"  {item['id']}: pilot nao fechou - {failed}. Fica Integrada para o dono{chat_hint(task)}.")


def _sweep_integrated(config: dict[str, Any]) -> None:
    """D-200: no solo, fecha a `Integrada` que ficou para tras (sem esperar o CI)."""

    delivery = config.get("delivery") or {}
    base = delivery.get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT

    def main_ci_of(number: int) -> tuple[str | None, str | None]:
        sha = gh_pr_merge_commit(ROOT, number)
        return sha, (commit_ci(ROOT, sha, 0, delivery.get("queue") or {}, base).verdict if sha else None)

    # Etapa acessoria: falha do gh aqui nao pode parar a integracao da fila.
    try:
        swept = sweep_integrated(config, main_ci_of)
    except SystemExit as reason:
        print(f"aviso: varredura das Integrada falhou ({reason}); a fila segue.")
        return
    for task, checks in swept:
        if task.get("finish", {}).get("mode") == "auto":
            print(f"  {task['id']}: fechada pela varredura do pilot (R7) como {task['status']}.")
        else:
            failed = "; ".join(f"{c['check']}: {c['evidence']}" for c in checks if not c["ok"])
            print(f"  {task['id']}: varredura do pilot nao fechou - {failed}. Fica Integrada{chat_hint(task)}.")


def _after_merge(item: dict[str, Any], ci_timeout_seconds: float, config: dict[str, Any]) -> None:
    """R5 passo 6 (D-128): limpar, atualizar a principal e provar a combinacao."""
    _close_dependabot_prs(item["id"])
    _cleanup_worktree(item["id"])
    _delete_local_branch(item, (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT)
    _update_main_tree()
    sha, verdict = _watch_main_ci(item, ci_timeout_seconds, config)
    _auto_finish(item, config, sha, verdict)
    _chat_rename(item)


def _chat_rename(item: dict[str, Any]) -> None:
    """D-188: depois de integrar (e do pilot fechar ou nao), diz ao chat
    gerente qual sessao renomear para a etapa final da demanda. D-194: se
    ninguem ler, a proxima varredura de qualquer chat (`chat --pending`) acha."""
    task = find_task(item["id"])
    pending = pending_rename(task) if task is not None else None
    if pending:
        print(rename_line(pending))


def _import_cloud_prs(config: dict[str, Any]) -> None:
    """D-130/D-214: ao iniciar, grava os PRs da nuvem (rotulo guia:fila) nas demandas, em `Em PR`.

    D-219: e adota a auditoria aprovada que o dono comentou no head vivo do PR.
    """
    # Etapa acessoria: falha do gh aqui nao pode parar a integracao da fila.
    try:
        imported, warnings = import_labeled()
        warnings += adopt_labeled(config)
    except SystemExit as reason:
        print(f"aviso: importacao da nuvem falhou ({reason}); a fila segue.")
        return
    for warning in warnings:
        print(f"aviso: {warning}")
    if imported:
        print(f"Importados da nuvem (Em PR, fora da fila ate o queue add): {', '.join(imported)} - {NEXT_STEPS}")


def _dependabot_on_idle(config: dict[str, Any]) -> None:
    """D-129 (R11): fila vazia -> lote do Dependabot, se houver bumps e nenhum lote aberto."""
    lote = on_idle(config)
    if lote:
        prs = ", ".join(f"#{n}" for n in lote["dependabot"]["prs"])
        print(f"Fila vazia: lote do Dependabot criado como {lote['id']} ({prs}). Rode a pr-bump num chat.")


PASS_EMPTY, PASS_STOPPED, PASS_ONCE = "empty", "stopped", "once"


def _eligible(data: dict[str, Any], tried: set[str]) -> list[dict[str, Any]]:
    """Elegiveis na ordem; com a fila congelada pela main (D-216), so os hotfix."""
    status_of = lambda task_id: (find_task(task_id) or {}).get("status")  # noqa: E731
    hotfix_only = bool(data.get("frozenReason"))
    return [item for item, why in ordered(data["items"], status_of)
            if why is None and item["id"] not in tried and (not hotfix_only or item.get("priority") == PRIORITY_HOTFIX)]


def _pass(config: dict[str, Any], tried: set[str], once: bool) -> tuple[int, str]:
    """Integra o que esta elegivel; devolve (integrados, por que parou)."""
    delivery = config.get("delivery") or {}
    queue_cfg = delivery.get("queue") or {}
    base = delivery.get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    ci_timeout = float(queue_cfg.get("ciTimeoutMinutes") or CI_TIMEOUT_MINUTES_DEFAULT) * 60
    merged = 0
    while True:
        data = load()
        if data["paused"]:
            print(f"Fila parada: {data.get('pausedReason')}")
            return merged, PASS_STOPPED
        if data.get("frozenReason") and _thaw_if_main_green(config, data):
            data = load()
        frozen = bool(data.get("frozenReason"))
        eligible = _eligible(data, tried)
        if frozen and not eligible:
            print(f"Fila congelada: {data['frozenReason']}. Integra so hotfix (CI verde no head rebaseado); "
                  + _thaw_hint(data) + ".")
            return merged, PASS_STOPPED
        if not eligible:
            if not data["items"]:
                _dependabot_on_idle(config)
            return merged, PASS_EMPTY
        item = eligible[0]
        tried.add(item["id"])
        print(f"Integrando {item['id']} (PR #{item['pr']})...")
        heartbeat()
        try:
            outcome = integrate(item, base, ci_timeout, queue_cfg, frozen=frozen)
        except Conflict as reason:
            if queue_cfg.get("conflicts", CONFLICTS_RETURN) == CONFLICTS_MANAGER:
                _hold_conflict(item, str(reason))
            else:
                _finish_item(item, "returned", str(reason))
            continue
        except Returned as reason:
            _finish_item(item, "returned", str(reason))
            continue
        if outcome == "merged":
            _finish_item(item, "merged")
            heartbeat()
            _after_merge(item, ci_timeout, config)
            merged += 1
            if once:
                return merged, PASS_ONCE


def _handed_over(tried: set[str], stale_minutes: float) -> bool:
    """D-204: fila vazia e lease solto - chegou item depois da ultima leitura?

    Quem enfileira grava o item e so depois le o lease (`_executor_spawn`);
    aqui o lease ja saiu e so depois a fila e relida. Se o chat viu o lease
    ainda vivo e nao subiu ninguem, este executor ve o item e retoma. Retomar
    e pegar o lease de novo: se outro executor ja o pegou, ele integra.
    """
    data = load()
    if data["paused"] or not _eligible(data, tried):
        return False
    try:
        acquire_lease(stale_minutes)
    except SystemExit:
        return False
    print("Item novo chegou enquanto o executor saia: retomando.")
    return True


def run(config: dict[str, Any], once: bool = False) -> int:
    """Passa pela fila ate esvaziar; devolve quantos itens foram integrados."""
    queue_cfg = (config.get("delivery") or {}).get("queue") or {}
    # D-216: `freezeOn` mal escrito recusa ANTES de qualquer merge - validado so no
    # CI da main (depois do merge), ele deixava integrar sem acompanhar a combinacao.
    freeze_scope(queue_cfg)
    stale = float(queue_cfg.get("leaseStaleMinutes") or LEASE_STALE_MINUTES_DEFAULT)
    acquire_lease(stale)
    _import_cloud_prs(config)
    merged = 0
    tried: set[str] = set()
    try:
        _sweep_integrated(config)
        while True:
            count, why = _pass(config, tried, once)
            merged += count
            release_lease()
            if why != PASS_EMPTY or not _handed_over(tried, stale):
                break
    finally:
        release_lease()
    return merged


__all__ = ["CONFLICTS_MANAGER", "CONFLICTS_RETURN", "Conflict", "LEASE_FILE", "Returned", "acquire_lease", "integrate", "release_lease", "run"]
