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
  de squash sem rodar o portao local completo (`--rerun-gate` roda). "Verde" e
  prova de que algo rodou: check runs do SHA exato, todas concluidas, nenhuma
  vermelha e ao menos uma com sucesso. O merge continua exigindo CI verde no
  head rebaseado (executor);
- a mensagem de squash e de um head (`pr.shippedHead`): commit novo da nuvem
  depois do ship pede outro ship antes do `queue add`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from _constants import DELIVERY_BASE_BRANCH_DEFAULT, STATUS_IN_QUEUE
from _git_ops import git_output
from _github import gh_head_check_runs, gh_pr_state
from _merge_queue import find, load

PR_SOURCE_CLOUD = "cloud"
SHIP_BLOCK_START = "<!-- guia:ship -->"
SHIP_BLOCK_END = "<!-- /guia:ship -->"
_SHIP_BLOCK = re.compile(re.escape(SHIP_BLOCK_START) + r".*?" + re.escape(SHIP_BLOCK_END), re.DOTALL)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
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
    inner = line[1:]
    if inner.endswith("|") and not inner.endswith("\\|"):
        inner = inner[:-1]
    return [cell.strip().replace("\\|", "|") for cell in _CELL_SPLIT.split(inner)]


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
                "audite o head novo antes do ship (o portao executa o codigo do PR)")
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


def proof_signals(runs: list[dict[str, Any]], config: dict[str, Any]) -> list[dict[str, Any]]:
    """Os sinais que podem provar o commit: sem o status da auditoria (`delivery.audit.statusContext`).

    O workflow de auditoria so grava `success` quando o marcador aparece - ele
    sozinho "provaria" um commit em que nenhum teste rodou. A auditoria e
    conferida a parte (aprovada no HEAD).
    """
    audit_context = ((config.get("delivery") or {}).get("audit") or {}).get("statusContext")
    return [run for run in runs if not audit_context or run.get("name") != audit_context]


def ci_gate(task: dict[str, Any], root: Path, config: dict[str, Any], rerun: bool) -> tuple[str | None, str]:
    """(frase do portao, motivo): com o CI verde no head auditado, o CI e o portao.

    Frase None = o portao local roda; o motivo diz por que. Pressupoe o head
    auditado (o preflight recusa antes). Confere que o PR no GitHub esta no
    head local e le as check runs desse SHA - nao as "do PR", que podem ser de
    outro head.
    """
    if rerun:
        return None, "--rerun-gate pediu o portao local"
    head = git_output(root, "rev-parse", "HEAD")
    number = (task.get("pr") or {}).get("number")
    try:
        live = gh_pr_state(root, number).get("head")
    except SystemExit as reason:
        return None, f"sem ler o PR no GitHub ({reason})"
    if live != head:
        return None, f"o PR no GitHub esta em {str(live)[:12]}, nao no head local {str(head)[:12]}"
    proved, detail = ci_verdict(proof_signals(gh_head_check_runs(root, head), config))
    if not proved:
        return None, f"o CI nao provou o commit {head[:12]} ({detail})"
    base = (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    return (f"CI do PR verde no head auditado {head[:12]} ({detail}); portao local nao rodou - "
            f"o merge exige CI verde de novo no head rebaseado em {base} (`ship --rerun-gate` roda o local)"), ""


__all__ = [
    "PR_SOURCE_CLOUD",
    "SHIP_BLOCK_END",
    "SHIP_BLOCK_START",
    "build_cloud_pr_body",
    "ci_gate",
    "ci_verdict",
    "is_cloud_pr",
    "legacy_cloud_item",
    "md_cell",
    "parse_request_test_table",
    "proof_signals",
    "stale_message",
    "unaudited_head",
]
