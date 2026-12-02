"""CLI handler: gate (D-182)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _changelog import work_root
from _constants import DELIVERY_BASE_BRANCH_DEFAULT, PROCESS_FILE
from _gate import MODE_FULL, describe_pass, gate_commands, passed_entry, record_pass, run_gate
from _gate_delta import gate_env, merge_base
from _state import read_json
from _tasks import branch_task_id


def cmd_gate(args: argparse.Namespace) -> int:
    """Roda `delivery.gate.full` na arvore atual e grava o tree que passou.

    Sempre completo (D-215): grava a demanda da branch, e a passagem vira a
    base do portao de delta dos re-ships dela.
    """
    config = read_json(PROCESS_FILE, {})
    commands = gate_commands(config)
    if not commands:
        print("Guia Fluxo: sem delivery.gate.full - nada a rodar.", file=sys.stderr)
        return 0
    root = work_root(Path.cwd())
    entry = None if args.rerun else passed_entry(root, commands, full_only=True)
    if entry:
        print(f"{describe_pass(entry)}; --rerun roda de novo.")
        return 0
    failure = run_gate(root, commands, gate_env({"mode": MODE_FULL, "reason": "guia gate (sempre completo)"}))
    if failure:
        print(failure, file=sys.stderr)
        return 1
    base = (config.get("delivery") or {}).get("baseBranch") or DELIVERY_BASE_BRANCH_DEFAULT
    if record_pass(root, commands, branch_task_id(), base=merge_base(root, base)):
        print("portao ok - tree gravado; o ship nao roda de novo enquanto o HEAD tiver este conteudo.")
    else:
        print("portao ok - arvore suja, tree NAO gravado (commite e rode de novo para o ship reaproveitar).")
    return 0


__all__ = ["cmd_gate"]
