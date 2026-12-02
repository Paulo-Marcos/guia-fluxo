# Ship

Take the demand from its worktree to a pull request. All checks run before any effect: if one refuses, nothing was pushed and the state did not change.

{{include_per_target: _partials/run_cmd}}

```text
ship [D-NNN] --subject "<emoji> <type>(D-NNN): <title>" --body "<why>" --unlock-reason "<reason>"
```

- Commit first (`commit-message` builds the message); ship pushes what is committed.
- Run the gate with `gate` (not by hand) once the tree is committed: it records the tree that passed, and ship skips a tree already recorded instead of running the gate twice (`--rerun-gate` forces).
- Re-ship after an audit finding: when the fix is a small delta since the last FULL pass of this demand (same audit delta rule: no sensitive path, binary or new `[unlock:]`), ship runs the gate in **delta** mode - `GUIA_GATE_MODE=delta` and `GUIA_GATE_BASE=<last full head>` reach the project's gate (or `delivery.gate.delta` runs instead). The first ship is always full; `--full-gate` forces full. The PR's CI stays the full judge of the merge.
- Without an id, the demand comes from the `d-NNN-*` branch.
- Next step: `audit` on the new head - at levels `pr`/`queue`/`pilot`, go on without asking.

{{include_per_target: _partials/post_cli}}

{{include: _partials/conductor.md}}
