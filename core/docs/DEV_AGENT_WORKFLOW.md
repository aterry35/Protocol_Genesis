# Dev Agent Workflow (MVP)

## Scope

This document describes the safe internal development workflow for `GenesisDevAgent`.

## Goals

- Build the long-term backbone in `core/`
- Preserve existing runtime behavior (`./genesis run`, `./genesis configure`)
- Require explicit approval before patching files outside `core/`
- Maintain auditable patch/test/apply history

## Command Flow

1. `/dev plan <task>`
2. `/dev patch <task>`
3. Review patch in `core/.patches/<patch_id>.diff`
4. `/dev apply <patch_id>`
5. If patch touches files outside `core/`, final confirmation:
   - `APPLY <patch_id>`
   - or `ABORT <patch_id>`

## Audit

All Dev Agent actions are logged to:

- `core/.audit/dev_agent_audit.jsonl`

## Safety Boundaries

- `core/` is the writable workspace for backbone development.
- Patch validation rejects:
  - binary diffs
  - absolute paths
  - paths escaping the repo root
- Shell execution is not exposed; only whitelisted commands are executed internally.

