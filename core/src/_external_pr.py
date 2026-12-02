"""PR aberto fora do PC - pela sessao na nuvem (D-214).

O `queue import` grava o PR na demanda com `pr.source = "cloud"`. Dali o PR
segue o trilho de qualquer outro (audit -> ship -> queue add), com estas
diferencas, que moram aqui:

- o `ship` so roda depois da auditoria aprovada no HEAD: o portao executa o
  codigo do PR, e o rotulo pode vir de qualquer colaborador com escrita;
- o corpo e de quem abriu o PR: o `ship` o mantem e so acrescenta (ou troca,
  num ship seguinte) o bloco do Guia entre marcadores;
- a tabela Pedido -> Teste vem do corpo do PR quando a demanda nao tem uma;
- com o CI verde no head auditado, o CI e o portao: o `ship` grava a mensagem
  de squash sem rodar o portao local completo (`--rerun-gate`/`--full-gate`
  rodam). "Verde" e prova de teste no SHA exato: com checks obrigatorios na
  base, todos presentes e com sucesso; sem eles, so check runs (status de
  commit, como deploy ou bot, nao provam teste), todas concluidas, nenhuma
  vermelha nem pulada e ao menos uma com sucesso. O status da auditoria nunca
  conta. Leitura que falha cai no portao local. O merge continua exigindo CI
  verde no head rebaseado (executor);
- a mensagem de squash e de um head (`pr.shippedHead`): commit novo da nuvem
  depois do ship pede outro ship antes do `queue add`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from _constants import DELIVERY_BASE_BRANCH_DEFAULT, ROOT, STATUS_IN_QUEUE
from _delivery_facts import audit_workflow_context
from _git_ops import git_output
from _github import SIGNAL_CHECK_RUN, gh_head_check_runs, gh_pr_state, gh_required_contexts
from _scaffold import AUDIT_CONTEXT_DEFAULT
from _merge_queue import find, load

PR_SOURCE_CLOUD = "cloud"
SHIP_BLOCK_START = "<!-- guia:ship -->"
SHIP_BLOCK_END = "<!-- /guia:ship -->"
_SHIP_BLOCK = re.compile(re.escape(SHIP_BLOCK_START) + r".*?" + re.escape(SHIP_BLOCK_END), re.DOTALL)
_FENCE = re.compile(r"^\s*(```|~~~)")
# Conclusoes de check run que nao barram, mas tambem nao provam nada sozinhas.
_NEUTRAL = frozenset({"skipped", "neutral"})


def md_cell(value: str) -> str:
    """Texto seguro numa celula de tabela markdown."""
    return value.replace("|", "\\|").replace("\n", " ")


def _cells(line: str) -> list[str] | None:
    """Celulas de uma linha de tabela markdown (`| a | b |`); `\\|` e pipe dentro da celula."""
    line = line.strip()
    if not line.startswith("|"):
        return None
    cells, buffer, index, inner = [], [], 0, line[1:]
    while index < len(inner):
        char = inner[index]
        pair = inner[index:index + 2]
        if pair in ("\\|", "\\\\"):  # `\|` e pipe escapado; `\\` e barra literal (o pipe depois separa)
            buffer.append("|" if pair == "\\|" else pair)
            index += 2
            continue
        if char == "|":
            cells.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
        index += 1
    cells.append("".join(buffer))
    if len(cells) > 1 and not cells[-1].strip():
        cells.pop()  # o `|` que fecha a linha
    return [cell.strip() for cell in cells]


def _outside_fences(body: str) -> list[str]:
    """As linhas do corpo fora de blocos de codigo cercados (``` ou ~~~): exemplo nao e a tabela."""
    lines: list[str] = []
    fenced = False
    for line in (body or "").splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            lines.append("")  # corta uma tabela que encoste na cerca
            continue
        lines.append("" if fenced else line)
    return lines


def parse_request_test_table(body: str) -> list[dict[str, str]]:
    """A tabela `| Pedido | Teste |` de um corpo de PR - a que a nuvem escreve e a do ship.

    Acha pelo cabecalho, nao pelo titulo da secao (a nuvem escreve "Pedido → teste",
    "Pedido -> Teste"...). So a primeira tabela fora de bloco de codigo; linha sem
    as duas celulas fica de fora.
    """
    lines = _outside_fences(body)
    for index, line in enumerate(lines):
        header = _cells(line)
        if not header or len(header) < 2 or [h.lower() for h in header[:2]] != ["pedido", "teste"]:
            continue
        rows: list[dict[str, str]] = []
        for row_line in lines[index + 1:]:
            cells = _cells(row_line)
            if cells is None:
                break
            if all(set(cell) <= set("-: ") for cell in cells):
                continue  # a linha |---|---|
            if len(cells) >= 2 and cells[0]:
                rows.append({"request": cells[0], "test": cells[1] or "faltando"})
        return rows
    return []


def build_cloud_pr_body(existing: str, task: dict[str, Any], gate: str, message: str,
                        no_changelog: str | None, footer: str | None) -> str:
    """O corpo da nuvem fica; o bloco do Guia vai no fim (e e trocado, nao repetido, no proximo ship)."""
    original = _SHIP_BLOCK.sub("", existing or "").rstrip()
    block = [SHIP_BLOCK_START, "## Guia Fluxo: ship", "", f"Portão: {gate}", ""]
    if not parse_request_test_table(original) and task.get("requestToTest"):
        block += ["### Pedido → Teste", "", "| Pedido | Teste |", "|---|---|"]
        block += [f"| {md_cell(item['request'])} | {md_cell(item['test'])} |" for item in task["requestToTest"]]
        block.append("")
    if no_changelog:
        block += [f"Sem fragmento de CHANGELOG: {no_changelog}", ""]
    block += [f"<details><summary>Mensagem de squash (.guia/queue/{task['id']}.msg)</summary>", "", "~~~~",
              message.rstrip(), "~~~~", "", "</details>", "", f"Demanda: {task['id']}"]
    if footer:
        block += ["", footer]
    block.append(SHIP_BLOCK_END)
    return (original + "\n\n" if original else "") + "\n".join(block) + "\n"


def legacy_cloud_item(task: dict[str, Any]) -> bool:
    """Item que o `queue import` antigo (<= 0.12.0) pos na fila sem auditoria nem mensagem de squash.

    O ship o aceita para gravar a mensagem; o `queue add` completa o item depois.
    """
    item = find(load(), task["id"]) if task.get("status") == STATUS_IN_QUEUE else None
    return bool(item) and item.get("enqueuedBy") == "cloud-label" and not item.get("auditedSha")


def is_cloud_pr(task: dict[str, Any]) -> bool:
    """O PR da demanda foi aberto pela nuvem (o corpo e dela)."""
    return (task.get("pr") or {}).get("source") == PR_SOURCE_CLOUD or legacy_cloud_item(task)


# `pull`/`merge`/`checkout` no worktree rodam hooks do proprio branch (core.hooksPath relativo):
# codigo nao auditado. `reset --hard` nao dispara hook.
UPDATE_WITHOUT_HOOKS = "atualize o worktree sem rodar hook do PR: `git fetch origin` e `git reset --hard origin/<branch>`"


def unaudited_head(task: dict[str, Any], head: str | None) -> str | None:
    """Por que o ship de um PR da nuvem nao pode rodar neste head (None = auditado e aprovado nele).

    O portao executa o codigo do PR; o rotulo pode vir de qualquer colaborador
    com escrita. A leitura hostil da auditoria vem antes de qualquer execucao.
    """
    audit = task.get("audit") or {}
    if audit.get("result") == "approved" and head and audit.get("auditedSha") == head:
        return None
    if audit.get("result") == "approved":
        return (f"a auditoria aprovada e do head {str(audit.get('auditedSha'))[:12]}, mas o HEAD e {str(head)[:12]}: "
                f"audite o head novo antes do ship (o portao executa o codigo do PR) - {UPDATE_WITHOUT_HOOKS}")
    return "audite o head antes do ship: `guia audit --report ... --approve` (o portao executa o codigo do PR)"


def stale_message(task: dict[str, Any], head: str | None) -> str | None:
    """A mensagem de squash de um PR da nuvem e de outro head: commit novo depois do ship."""
    shipped = (task.get("pr") or {}).get("shippedHead")
    if not is_cloud_pr(task) or not shipped or not head or shipped == head:
        return None
    return (f"a mensagem de squash e do head {shipped[:12]}, mas o PR esta em {head[:12]}: "
            "rode o ship de novo (marcas [unlock:] e bloco do corpo do head novo)")


def ci_verdict(runs: list[dict[str, Any]]) -> tuple[bool, str]:
    """(o CI provou o commit?, por que) a partir das check runs de UM SHA.

    Prova = todas concluidas, nenhuma vermelha e ao menos uma com sucesso.
    Nenhum check, so pulados/neutros, ou algo ainda rodando nao provam nada.
    """
    if not runs:
        return False, "nenhum check rodou neste commit"
    running = [r.get("name") or "?" for r in runs if r.get("status") != "completed"]
    if running:
        return False, f"ainda rodando: {', '.join(running)}"
    failing = [f"{r.get('name') or '?'} ({r.get('conclusion')})" for r in runs
               if r.get("conclusion") not in _NEUTRAL and r.get("conclusion") != "success"]
    if failing:
        return False, f"vermelho em {', '.join(failing)}"
    passed = [r for r in runs if r.get("conclusion") == "success"]
    if not passed:
        return False, "nenhum check passou (so pulados ou neutros)"
    skipped = len(runs) - len(passed)
    return True, f"{len(passed)} check(s) com sucesso" + (f", {skipped} pulado(s)/neutro(s)" if skipped else "")


def proof_signals(runs: list[dict[str, Any]], config: dict[str, Any],
                  extra: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Os sinais sem os contextos da auditoria: o configurado (`delivery.audit.statusContext`) e os `extra`.

    O workflow de auditoria so grava `success` quando o marcador aparece - ele
    sozinho "provaria" um commit em que nenhum teste rodou. A auditoria e
    conferida a parte (aprovada no HEAD). Quem resolve os contextos padrao e o
    `audit_contexts`.
    """
    configured = ((config.get("delivery") or {}).get("audit") or {}).get("statusContext")
    excluded = {name for name in (configured, *extra) if name}
    return [run for run in runs if run.get("name") not in excluded]


def audit_contexts() -> tuple[str, ...]:
    """Os nomes que o status da auditoria pode ter alem do configurado: o do workflow da BASE e o padrao.

    Lido da arvore principal, nunca do worktree do PR: um PR que renomeasse o
    contexto faria o status real da auditoria voltar a contar como prova.
    """
    return tuple(dict.fromkeys(name for name in (audit_workflow_context(ROOT), AUDIT_CONTEXT_DEFAULT) if name))


def ci_proof(signals: list[dict[str, Any]], required: list[str] | None) -> tuple[bool, str]:
    """(o CI provou TESTE no commit?, por que) - `signals` ja sem a auditoria.

    Com checks obrigatorios na base: todos presentes e com sucesso (pulado nao
    vale). Sem eles: so check runs contam (status de commit vem de deploy, bot,
    qualquer conta com statuses:write), e nenhuma pode ter sido pulada.
    """
    names = {signal.get("name") for signal in signals}
    required = [name for name in required or [] if name]
    if required:
        missing = [name for name in required if name not in names]
        if missing:
            return False, f"faltam checks obrigatorios: {', '.join(missing)}"
        mandatory = [signal for signal in signals if signal.get("name") in required]
        proved, detail = ci_verdict(mandatory)
        not_run = [s.get("name") or "?" for s in mandatory if s.get("conclusion") in _NEUTRAL]
        if proved and not_run:
            return False, f"check obrigatorio pulado ou neutro: {', '.join(not_run)}"
        return proved, (f"{detail}, obrigatorios da base" if proved else detail)
    runs = [signal for signal in signals if signal.get("kind") == SIGNAL_CHECK_RUN]
    proved, detail = ci_verdict(runs)
    if not proved:
        return False, detail
    skipped = [r.get("name") or "?" for r in runs if r.get("conclusion") in _NEUTRAL]
    if skipped:
        return False, f"base sem checks obrigatorios e job pulado nao prova: {', '.join(skipped)}"
    return True, f"{detail}; base sem checks obrigatorios, status de commit nao contam"


def ci_gate(task: dict[str, Any], root: Path, config: dict[str, Any], force_local: bool) -> tuple[str | None, str]:
    """(frase do portao, motivo): com o CI verde no head auditado, o CI e o portao.

    Frase None = o portao local roda; o motivo diz por que. Pressupoe o head
    auditado (o preflight recusa antes). Confere que o PR no GitHub esta no
    head local e le as check runs desse SHA - nao as "do PR", que podem ser de
    outro head.
    """
    if force_local:
        return None, "--rerun-gate/--full-gate pediu o portao local"
    head = git_output(root, "rev-parse", "HEAD")
    number = (task.get("pr") or {}).get("number")
    try:
        live = gh_pr_state(root, number).get("head")
    except SystemExit as reason:
        return None, f"sem ler o PR no GitHub ({reason})"
    if live != head:
        return None, f"o PR no GitHub esta em {str(live)[:12]}, nao no head local {str(head)[:12]}"
    signals, error = gh_head_check_runs(root, head)
    if signals is None:
        return None, f"sem ler os checks do commit ({error})"
    base = (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    excluded = audit_contexts()
    required = [name for name in gh_required_contexts(root, base) or [] if name not in excluded]
    proved, detail = ci_proof(proof_signals(signals, config, excluded), required)
    if not proved:
        return None, f"o CI nao provou o commit {head[:12]} ({detail})"
    return (f"CI do PR verde no head auditado {head[:12]} ({detail}); portao local nao rodou - "
            f"o merge exige CI verde de novo no head rebaseado em {base} (`ship --rerun-gate` roda o local)"), ""


__all__ = [
    "PR_SOURCE_CLOUD",
    "SHIP_BLOCK_END",
    "SHIP_BLOCK_START",
    "UPDATE_WITHOUT_HOOKS",
    "audit_contexts",
    "build_cloud_pr_body",
    "ci_gate",
    "ci_proof",
    "ci_verdict",
    "is_cloud_pr",
    "legacy_cloud_item",
    "md_cell",
    "parse_request_test_table",
    "proof_signals",
    "stale_message",
    "unaudited_head",
]
