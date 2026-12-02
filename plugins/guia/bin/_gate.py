"""Portao completo (`delivery.gate.full`) com registro por tree (D-182).

O mesmo commit passava duas vezes pelo portao: uma antes do `ready`, outra
dentro do `ship` - meia hora cada neste repo. O que o portao julga e o
conteudo, nao o commit: um tree aprovado com os mesmos comandos continua
aprovado. Por isso cada passagem limpa grava `HEAD^{tree}` + a impressao dos
comandos em `.guia/gate-passed.json` (estado local, fora do git), e o `ship`
pula o que ja passou. Arvore suja nao grava: o tree do HEAD nao seria o que
rodou.

D-215: cada passagem grava tambem a demanda, o modo (`full`/`delta`) e a base
(merge-base com a base do PR). A ultima passagem COMPLETA da demanda e o ponto
de partida do re-ship enxuto (`_gate_delta`).
"""

from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from _clock import now_iso
from _constants import GUIA_DIR
from _git_ops import git_output
from _state import read_json, write_json

GATE_FILE = GUIA_DIR / "gate-passed.json"
GATE_KEEP = 50
TAIL_LINES = 15


MODE_FULL = "full"
MODE_DELTA = "delta"


def _gate_config(config: dict[str, Any]) -> dict[str, Any]:
    return ((config.get("delivery") or {}).get("gate") or {})


def gate_commands(config: dict[str, Any]) -> list[str]:
    return list(_gate_config(config).get("full") or [])


def gate_delta_commands(config: dict[str, Any]) -> list[str]:
    """`delivery.gate.delta` (D-215): comando enxuto proprio, opcional; vazio = o `full` le o modo pelo env."""
    return list(_gate_config(config).get("delta") or [])


def _fingerprint(commands: list[str]) -> str:
    return hashlib.sha256("\n".join(commands).encode("utf-8")).hexdigest()[:16]


def clean_tree(root: Path) -> str | None:
    """`HEAD^{tree}` quando a arvore esta limpa; suja (ou sem HEAD), None."""
    if git_output(root, "status", "--porcelain"):
        return None
    return git_output(root, "rev-parse", "HEAD^{tree}") or None


def _key(root: Path, commands: list[str]) -> tuple[str, str] | None:
    """(tree, impressao dos comandos) que identifica uma passagem; sem tree limpo ou sem comandos, None."""
    tree = clean_tree(root)
    if not tree or not commands:
        return None
    return tree, _fingerprint(commands)


def passed_entry(root: Path, commands: list[str], full_only: bool = False) -> dict[str, Any] | None:
    """O registro de quando este tree passou por estes comandos, se passou.

    `full_only` (D-215): so vale a passagem COMPLETA - `guia gate` e
    `ship --full-gate` prometem o portao completo e nao aceitam um delta.
    """
    key = _key(root, commands)
    if not key:
        return None
    entries = read_json(GATE_FILE, {}).get("passed") or []
    return next((e for e in entries if (e.get("tree"), e.get("gate")) == key
                 and (not full_only or e.get("mode", MODE_FULL) == MODE_FULL)), None)


def describe_pass(entry: dict[str, Any]) -> str:
    """A frase de quando o tree passou, comum ao `guia gate` e ao `ship`."""
    mode = " (portao de delta)" if entry.get("mode") == MODE_DELTA else ""
    return f"portao ja passou neste tree{mode} em {entry.get('at')} (commit {str(entry.get('head'))[:12]})"


def full_passes(commands: list[str]) -> list[dict[str, Any]]:
    """Passagens COMPLETAS destes comandos, da mais nova para a mais velha (sem `mode` = anterior a D-215 = completa)."""
    if not commands:
        return []
    gate = _fingerprint(commands)
    entries = read_json(GATE_FILE, {}).get("passed") or []
    return [e for e in reversed(entries) if e.get("gate") == gate and e.get("mode", MODE_FULL) == MODE_FULL]


def record_pass(root: Path, commands: list[str], task_id: str | None = None, mode: str = MODE_FULL,
                base: str | None = None) -> bool:
    """Grava o tree aprovado; arvore suja nao grava (devolve False).

    `commands` e sempre o `gate.full` (a identidade do portao), mesmo quando o
    modo delta rodou o `gate.delta`: o tree passou pelo portao deste projeto.
    """
    key = _key(root, commands)
    if not key:
        return False
    tree, gate = key
    entries = [e for e in read_json(GATE_FILE, {}).get("passed") or [] if (e.get("tree"), e.get("gate")) != (tree, gate)]
    entry = {"tree": tree, "gate": gate, "head": git_output(root, "rev-parse", "HEAD"), "at": now_iso(), "mode": mode}
    if task_id:
        entry["task"] = task_id
    if base:
        entry["base"] = base
    entries.append(entry)
    write_json(GATE_FILE, {"passed": entries[-GATE_KEEP:]})
    return True


def run_gate(root: Path, commands: list[str], env: dict[str, str] | None = None) -> str | None:
    """Roda cada comando em `root`; None se todos passaram, senao o motivo.

    `env` (D-215) entra por cima do ambiente atual: o contrato `GUIA_GATE_*`.
    """
    environ = {**os.environ, **env} if env else None
    for command in commands:
        try:
            result = subprocess.run(
                shlex.split(command, posix=os.name != "nt"),
                cwd=root, text=True, encoding="utf-8", errors="replace", capture_output=True, env=environ,
            )
        except FileNotFoundError:
            return f"portao: comando nao encontrado: {command}"
        if result.returncode != 0:
            tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:])
            return f"portao falhou em `{command}` (exit {result.returncode}):\n{tail}"
    return None


__all__ = [
    "GATE_FILE",
    "MODE_DELTA",
    "MODE_FULL",
    "clean_tree",
    "describe_pass",
    "full_passes",
    "gate_commands",
    "gate_delta_commands",
    "passed_entry",
    "record_pass",
    "run_gate",
]
