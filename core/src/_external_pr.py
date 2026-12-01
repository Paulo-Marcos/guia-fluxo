"""PR aberto fora do PC - pela sessao na nuvem (D-214).

O `queue import` grava o PR na demanda com `pr.source = "cloud"`. Dali o PR
segue o trilho de qualquer outro (audit -> ship -> queue add), com tres
diferencas que moram aqui:

- o corpo e de quem abriu o PR: o `ship` o mantem e so acrescenta (ou troca,
  num ship seguinte) o bloco do Guia entre marcadores;
- a tabela Pedido -> Teste vem do corpo do PR quando a demanda nao tem uma;
- com o CI do PR verde no head auditado, o CI e o portao: o `ship` grava a
  mensagem de squash sem rodar o portao local completo (`--rerun-gate` roda).
  O merge continua exigindo CI verde no head rebaseado (executor).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from _constants import DELIVERY_BASE_BRANCH_DEFAULT, STATUS_IN_QUEUE
from _git_ops import git_output
from _github import checks_policy, gh_pr_checks, gh_pr_state
from _merge_queue import find, load

PR_SOURCE_CLOUD = "cloud"
SHIP_BLOCK_START = "<!-- guia:ship -->"
SHIP_BLOCK_END = "<!-- /guia:ship -->"
_SHIP_BLOCK = re.compile(re.escape(SHIP_BLOCK_START) + r".*?" + re.escape(SHIP_BLOCK_END), re.DOTALL)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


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


def parse_request_test_table(body: str) -> list[dict[str, str]]:
    """A tabela `| Pedido | Teste |` de um corpo de PR - a que a nuvem escreve e a do ship.

    Acha pelo cabecalho, nao pelo titulo da secao (a nuvem escreve "Pedido → teste",
    "Pedido -> Teste"...). So a primeira tabela; linha sem as duas celulas fica de fora.
    """
    lines = (body or "").splitlines()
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


def ci_gate(task: dict[str, Any], root: Path, config: dict[str, Any], rerun: bool) -> tuple[str | None, str]:
    """(frase do portao, motivo): com o CI do PR verde no head auditado, o CI e o portao.

    Frase None = o portao local roda; o motivo diz por que. Conferido no momento
    do ship: o head local, o do PR no GitHub e o auditado sao o mesmo commit, e
    os checks desse head estao verdes (leitura unica, sem esperar).
    """
    if rerun:
        return None, "--rerun-gate pediu o portao local"
    head = git_output(root, "rev-parse", "HEAD")
    audit = task.get("audit") or {}
    if audit.get("result") != "approved" or audit.get("auditedSha") != head:
        return None, "o head local nao e o auditado: o CI so vale como portao no head auditado"
    number = (task.get("pr") or {}).get("number")
    try:
        live = gh_pr_state(root, number).get("head")
    except SystemExit as reason:
        return None, f"sem ler o PR no GitHub ({reason})"
    if live != head:
        return None, f"o PR no GitHub esta em {str(live)[:12]}, nao no head local"
    policy, no_checks = checks_policy(((config.get("delivery") or {}).get("queue")))
    reading = gh_pr_checks(root, number, 0, policy=policy, no_checks=no_checks)
    if reading.verdict != "pass":
        return None, f"CI do PR nao esta verde ({reading.detail})"
    base = (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    return (f"CI do PR verde no head auditado {head[:12]} ({reading.detail}); portao local nao rodou - "
            f"o merge exige CI verde de novo no head rebaseado em {base} (`ship --rerun-gate` roda o local)"), ""


__all__ = [
    "PR_SOURCE_CLOUD",
    "SHIP_BLOCK_END",
    "SHIP_BLOCK_START",
    "build_cloud_pr_body",
    "ci_gate",
    "is_cloud_pr",
    "legacy_cloud_item",
    "md_cell",
    "parse_request_test_table",
]
