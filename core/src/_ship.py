"""`guia ship`: do worktree da demanda ao PR (D-122, R3/R4).

Todas as conferencias vem antes de qualquer efeito: se uma recusa, nada foi
empurrado, nenhum PR foi aberto e o estado nao mudou. Depois: push, PR
aberto ou atualizado (titulo = assunto do commit, corpo montado da demanda),
mensagem de squash gravada em `.guia/queue/<ID>.msg` e status `Em PR`. O
portao nao roda de novo num tree que ja passou por ele (D-182, `_gate`) e,
no re-ship de um delta pequeno, roda em modo delta (D-215, `_gate_delta`).

PR da nuvem (D-214, `_external_pr`): o corpo da nuvem fica (o ship so
acrescenta o bloco dele), a tabela pode vir do corpo do PR e, com o CI do PR
verde no head auditado, o CI e o portao.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from _changelog import changelog_settings, work_root
from _clock import now_iso
from _commit import compose_commit_message, unlock_marks
from _constants import (
    DELIVERY_BASE_BRANCH_DEFAULT,
    DELIVERY_MODE,
    DELIVERY_MODE_PR,
    GUIA_DIR,
    STATUS_AWAITING_VALIDATION,
    STATUS_AWAITING_VALIDATION_ACCENTED,
    STATUS_IN_DEVELOPMENT,
    STATUS_IN_PR,
    STATUS_IN_QUEUE,
)
from _external_pr import (
    PR_SOURCE_CLOUD,
    build_cloud_pr_body,
    ci_gate,
    is_cloud_pr,
    legacy_cloud_item,
    md_cell,
    parse_request_test_table,
    unaudited_head,
)
from _gate import describe_pass, gate_commands, passed_entry, record_pass, run_gate
from _gate_delta import describe_plan, gate_env, gate_plan, merge_base
from _git_ops import current_branch, git_output
from _github import gh_pr_body, gh_pr_upsert
from _merge_queue import STATE_CONFLICT, find, load

QUEUE_DIR = GUIA_DIR / "queue"
SHIPPABLE_STATUSES = frozenset({
    STATUS_IN_DEVELOPMENT,
    STATUS_AWAITING_VALIDATION,
    STATUS_AWAITING_VALIDATION_ACCENTED,
    STATUS_IN_PR,
})
REQUEST_TEST_SEPARATOR = "::"


def parse_request_test(raw: str) -> dict[str, str]:
    """`"pedido :: teste"` -> {request, test}; sem teste, fica "faltando"."""
    request, _sep, test = raw.partition(REQUEST_TEST_SEPARATOR)
    return {"request": request.strip(), "test": test.strip() or "faltando"}


def build_pr_body(task: dict[str, Any], why: str | None, no_changelog: str | None, footer: str | None) -> str:
    parts = ["## O que muda e por quê", "", (why or "").strip() or f"{task['title']}.", ""]
    parts += ["## Pedido → Teste", "", "| Pedido | Teste |", "|---|---|"]
    parts += [f"| {md_cell(item['request'])} | {md_cell(item['test'])} |" for item in task.get("requestToTest", [])]
    parts.append("")
    if no_changelog:
        parts += [f"Sem fragmento de CHANGELOG: {no_changelog}", ""]
    parts.append(f"Demanda: {task['id']}")
    if footer:
        parts += ["", footer]
    return "\n".join(parts) + "\n"


def _refuse(message: str) -> None:
    raise SystemExit(f"ship recusado: {message}")


def _check_gate(root: Path, config: dict[str, Any], task: dict[str, Any], base: str, args: Any) -> None:
    """O portao, menos o tree que ja passou por ele (D-182); passando, grava.

    D-215: no re-ship de delta pequeno o portao roda em modo delta - o plano
    vai ao projeto por `GUIA_GATE_MODE`/`GUIA_GATE_BASE` (`_gate_delta`).
    """
    commands = gate_commands(config)
    if not commands:
        print("Guia Fluxo: sem delivery.gate.full - portao NAO conferido pelo ship.", file=sys.stderr)
        return
    force_full = bool(getattr(args, "full_gate", False))
    entry = None if getattr(args, "rerun_gate", False) else passed_entry(root, commands, full_only=force_full)
    if entry:
        print(f"Guia Fluxo: {describe_pass(entry)} - nao roda de novo (--rerun-gate forca).", file=sys.stderr)
        return
    plan = gate_plan(root, config, task, base, force_full)
    print(f"Guia Fluxo: {describe_plan(plan)}.", file=sys.stderr)
    failure = run_gate(root, plan["commands"], gate_env(plan))
    if failure:
        _refuse(f"[modo {plan['mode']}] {failure}")
    record_pass(root, commands, task["id"], plan["mode"], merge_base(root, base))


def _gate_summary(root: Path, commands: list[str]) -> str:
    """D-214: o resultado do portao em uma frase, lido do registro que o `_check_gate` deixou."""
    if not commands:
        return "sem delivery.gate.full - NAO conferido pelo ship"
    entry = passed_entry(root, commands)
    return ", ".join(f"`{c}`" for c in commands) + (f" - {describe_pass(entry)}" if entry else "")


def _marks_that_survive_rebase(root: Path, base: str) -> set[str]:
    """Travas desbloqueadas em commits que o rebase da fila mantem (D-167).

    O `update-branch --rebase` do GitHub descarta commit vazio e merge: uma marca
    so neles some, e o lock-check do PR reprova depois (visto na D-157, PR #49).
    """
    shas = (git_output(root, "log", "--no-merges", "--format=%H", f"origin/{base}..HEAD") or "").split()
    marks: set[str] = set()
    for sha in shas:
        if not (git_output(root, "diff-tree", "--no-commit-id", "--name-only", "-r", sha) or "").strip():
            continue  # commit vazio: o rebase o descarta
        marks |= unlock_marks(git_output(root, "log", "-1", "--format=%B", sha) or "")
    return marks


def _queue_conflict(task: dict[str, Any]) -> bool:
    """D-197: `Na fila` com o item em conflict - o gerente rebaseou e atualiza o PR (queue-control 3.4)."""
    item = find(load(), task["id"]) if task.get("status") == STATUS_IN_QUEUE else None
    return bool(item) and item.get("state") == STATE_CONFLICT


def preflight(task: dict[str, Any], config: dict[str, Any], args: Any, cwd: Path) -> dict[str, Any]:
    """Todas as conferencias; devolve o contexto do envio. Nao muda nada."""
    if DELIVERY_MODE != DELIVERY_MODE_PR:
        _refuse("ship e do modo pr (delivery.mode = \"pr\"); no direct o finish commita.")
    if task.get("status") not in SHIPPABLE_STATUSES and not _queue_conflict(task) and not legacy_cloud_item(task):
        _refuse(f"{task['id']} esta em '{task.get('status')}'.")
    delivery = config.get("delivery") or {}
    base = delivery.get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    branch = current_branch()
    if not branch or branch == base:
        _refuse(f"rode de dentro do worktree da demanda (branch atual: {branch or 'nenhuma'}).")
    root = work_root(cwd)
    dirty = git_output(root, "status", "--porcelain")
    if dirty:
        _refuse("ha mudanca nao commitada no worktree - o PR mostraria outra coisa:\n" + dirty)
    cloud = is_cloud_pr(task) and bool((task.get("pr") or {}).get("number"))
    gap = unaudited_head(task, git_output(root, "rev-parse", "HEAD")) if cloud else None
    if gap:
        _refuse(f"PR da nuvem: {gap}.")  # D-214: nada do PR executa antes da leitura hostil
    existing_body = gh_pr_body(root, task["pr"]["number"]) if cloud else None
    request_to_test = task.get("requestToTest") or parse_request_test_table(existing_body or "")
    if (delivery.get("pr") or {}).get("requestToTest", True) and not request_to_test:
        where = " (nem no corpo do PR da nuvem)" if cloud else ""
        _refuse(f'sem tabela Pedido -> Teste{where}: registre com `ready --request-test "pedido :: teste"`.')
    settings = changelog_settings(config)
    if settings["style"] == "fragments" and not args.no_changelog:
        if not list((root / settings["dir"]).glob(f"{task['id']}.*.md")):
            _refuse(
                f"sem fragmento de changelog para {task['id']}: `guia changelog add`, "
                'ou --no-changelog "<motivo>" para mudanca so interna.'
            )
    # A mensagem antes do portao (D-167): recusa por marca chega em segundos.
    message = compose_commit_message(task, args.unlock_reason, args.body, args.subject or task.get("commitSubject"))
    missing = sorted(unlock_marks(message) - _marks_that_survive_rebase(root, base))
    if missing:
        _refuse(
            "a(s) trava(s) " + ", ".join(missing) + " precisam da marca [unlock:<trava>] num commit que muda arquivos "
            "(o commit que toca o arquivo travado). Commit vazio ou merge some no rebase da fila e o lock-check do PR "
            "reprova. Refaca o commit da mudanca com a mensagem do `commit-message` (ela ja traz a marca)."
        )
    force_local = bool(getattr(args, "rerun_gate", False) or getattr(args, "full_gate", False))
    gate, why_local = ci_gate(task, root, config, force_local) if cloud else (None, "")
    if gate:
        print(f"Guia Fluxo: {gate}.", file=sys.stderr)
    else:
        if why_local:
            print(f"Guia Fluxo: PR da nuvem, portao local - {why_local}.", file=sys.stderr)
        _check_gate(root, config, task, base, args)  # D-215: completo ou delta, pelo plano dele
        gate = _gate_summary(root, gate_commands(config))
    return {"root": root, "base": base, "branch": branch, "message": message, "delivery": delivery,
            "gate": gate, "cloudBody": existing_body, "requestToTest": request_to_test}


def ship(task: dict[str, Any], config: dict[str, Any], args: Any, cwd: Path | None = None) -> dict[str, Any]:
    context = preflight(task, config, args, cwd or Path.cwd())
    root, branch = context["root"], context["branch"]
    push = subprocess.run(["git", "push", "-u", "origin", branch], cwd=root, text=True, capture_output=True)
    if push.returncode != 0:
        _refuse(f"push falhou: {(push.stderr or push.stdout).strip()}")
    title = context["message"].splitlines()[0]
    footer = (context["delivery"].get("pr") or {}).get("footer")
    if context["requestToTest"] and not task.get("requestToTest"):
        task["requestToTest"] = list(context["requestToTest"])  # D-214: lida do corpo do PR da nuvem
    if context["cloudBody"] is not None:
        body = build_cloud_pr_body(context["cloudBody"], task, context["gate"], context["message"],
                                   args.no_changelog, footer)
    else:
        body = build_pr_body(task, args.body, args.no_changelog, footer)
    pr = gh_pr_upsert(root, context["base"], branch, title, body)
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    (QUEUE_DIR / f"{task['id']}.msg").write_text(context["message"] + "\n", encoding="utf-8", newline="\n")
    if task.get("status") != STATUS_IN_QUEUE:  # D-197: o conflito segue na fila; o queue add o devolve a waiting
        task["status"] = STATUS_IN_PR
    source = (task.get("pr") or {}).get("source") or (PR_SOURCE_CLOUD if context["cloudBody"] is not None else None)
    head = git_output(root, "rev-parse", "HEAD")
    task["pr"] = {
        "number": pr["number"],
        "url": pr["url"],
        "branch": branch,
        "head": head,
        "shippedHead": head,  # D-214: de que head e a mensagem de squash
        "shippedAt": now_iso(),
        **({"source": source} if source else {}),
    }
    return task["pr"]


__all__ = ["QUEUE_DIR", "build_pr_body", "parse_request_test", "ship"]
