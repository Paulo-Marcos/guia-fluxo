# Ship

Take the demand from its worktree to a pull request. All checks run before any effect: if one refuses, nothing was pushed and the state did not change.

{{include_per_target: _partials/run_cmd}}

```text
ship [D-NNN] --subject "<emoji> <type>(D-NNN): <title>" --body "<why>" --unlock-reason "<reason>"
```

- Commit first (`commit-message` builds the message); ship pushes what is committed.
- Cloud PR (imported by `queue import`): audit first, then ship - ship refuses without the approved audit on HEAD. Ship keeps the cloud body and only appends (or, on a later ship, replaces) its own block with the gate result and the squash message; `--body` is not used. Without a table on the demand, ship reads the request -> test table from the PR body. A new cloud commit after ship needs a new audit and ship before `queue add`.
- Run the gate with `gate` (not by hand) once the tree is committed: it records the tree that passed, and ship skips a tree already recorded instead of running the gate twice (`--rerun-gate` forces).
- Re-ship after an audit finding: when the fix is a small delta since the last FULL pass of this demand (same audit delta rule: no sensitive path, binary or new `[unlock:]`), ship runs the gate in **delta** mode - `GUIA_GATE_MODE=delta` and `GUIA_GATE_BASE=<last full head>` reach the project's gate (or `delivery.gate.delta` runs instead). The first ship is always full; `--full-gate` forces full. The PR's CI stays the full judge of the merge.
- Without an id, the demand comes from the `d-NNN-*` branch.
- Next step: `audit` on the new head - at levels `pr`/`queue`/`pilot`, go on without asking. Cloud PR: the audit came before ship, so the next step is `queue add`; a new cloud commit is fetched with `git -c core.hooksPath=NUL fetch origin` + `git -c core.hooksPath=NUL reset --hard origin/<branch>` (`/dev/null` outside Windows): with the relative `core.hooksPath`, `pull`, `merge`, `checkout` and even `reset --hard` run the PR's own git hooks before the audit.

{{include_per_target: _partials/post_cli}}

{{include: _partials/conductor.md}}
