# Dev Agent Workflow

The Dev Agent safely evolves the Genesis backbone, primarily under `core/`, without breaking existing `./genesis run` or `./genesis configure` behavior.

## Workflow
1. Plan
2. Patch (proposed unified diff)
3. Test
4. Report
5. Await Apply / Abort

## Safety Constraints
- Prefer changes under `core/`.
- Do not silently modify runtime/configure flow or logic.
- Keep changes minimal and scoped.
- Never expose secrets or tokens in logs, diffs, or reports.
- Apply changes only after explicit approval.
