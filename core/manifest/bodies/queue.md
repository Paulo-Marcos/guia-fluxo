# Queue

The chat launches (`ship` -> `audit` -> `queue add`) and is free; one executor integrates one PR at a time.

{{include_per_target: _partials/run_cmd}}

```text
queue                     # list, with the reason each item waits
queue add [D-NNN] [--priority hotfix]
queue import              # PRs labeled guia:fila from the cloud -> recorded on the demand as `Em PR`
```

- `import` does NOT enqueue: the cloud PR lands on its demand (`Em PR`, request -> test table read from the PR body). Then the same path as any PR: `worktree add`, `audit --approve` on the head (before `ship`: the gate runs the PR's code), `ship` (keeps the cloud body, appends the gate result and the squash message), `queue add`. A demand already past import is left alone, so the label can stay on the PR.
- If `add` prints `alwaysHuman: ...`, the item waits for the developer's `approve`: tell them the reason.

{{include_per_target: _partials/post_cli}}
