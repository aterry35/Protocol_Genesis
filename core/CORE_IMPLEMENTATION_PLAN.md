# CORE_IMPLEMENTATION_PLAN.md
_Last updated: 2026-02-23_

## 0. Purpose

This document is the **phase-by-phase implementation roadmap** for Genesis Core and its integration into Genesis.

It translates the Core design docs into an execution plan with:

- implementation phases
- dependencies
- acceptance criteria
- testing gates
- rollout order

This is the working plan for building Genesis into a **behavior-aware, proactive, governed personal operating system**.

---

## 1. Canonical Direction (Decision Summary)

Genesis is being built as:

- **Core** = deterministic governance kernel
- **Cognitive Layer** = LLM reasoning/proposal layer
- **Behavior Engine** = adaptive pattern derivation
- **Proactive Engine** = trigger/scoring/cooldown/intervention subsystem
- **Executors** = side-effect adapters

Core must remain deterministic for:
- action validation
- policy decisions
- approvals
- panic-state protection
- audit logging

Adaptive learning belongs in:
- Behavior Engine (signals/patterns)
- Proactive scoring/personalization

LLMs may propose and draft.
Core decides.
Executors act.

---

## 2. Current Status (as of 2026-02-23)

### Core foundation modules (implemented)
- Phase 2.1 `event_ledger` ✅
- Phase 2.2 `action_registry` ✅
- Phase 2.3 `policy_engine` ✅
- Phase 2.4 `approval_manager` ✅

### Supporting infrastructure (implemented, evolving)
- Dev Agent patch pipeline + approvals ✅
- Deterministic template packs (event ledger, action registry, approval manager) ✅
- Observability dashboard MVP ✅

### Known implementation discipline lesson
Generic fallback source generation for `DETERMINISTIC` tasks caused invalid placeholder code in prior phases.

Mitigation now required:
- deterministic phases must use explicit deterministic template packs
- unknown deterministic tasks fail safe (no fabricated source files)
- fallback-generated Python must pass syntax validation before patch creation

---

## 3. Phase Execution Protocol (How We Implement Safely)

Every Core phase should follow this workflow:

1. Write/confirm design doc requirements
2. Add deterministic template pack (for `DETERMINISTIC` phase tasks)
3. Implement module(s) + tests
4. Run `python3 -m unittest discover -s core/tests -v`
5. Review patch via `/dev diff`
6. Apply patch
7. Re-run tests
8. Update docs/index/roadmap status

### Dev Agent constraints for Core phases
- Core-only changes by default
- No generic placeholder fallback for `DETERMINISTIC` phases
- Tests required for each phase
- Patch proposal must include `changed_files`, `generation_mode`, `test_results`

---

## 4. Phase Roadmap

## Phase 2.5 — Decision Pipeline Gateway (Next)

### Goal
Create the single deterministic entry point that processes `ActionProposal` objects:

`ActionRegistry -> PolicyEngine -> ApprovalManager -> (execute if allowed) -> EventLedger`

### Deliverables
- `core/decision_pipeline/` (or add under `core/approval_manager`/`core/policy_engine` if kept minimal)
- `ActionProposal` / `PipelineResult` dataclasses
- deterministic processing function/service
- event ledger logging hooks for each stage
- unit tests for green/yellow/red flows

### Acceptance Criteria
- Unknown action rejected before policy
- RED without approval does not execute
- Approval verification binds payload hash
- Panic-state override blocks RED
- All stages emit ledger events with `correlation_id`

### Tests (minimum)
- unknown action
- green pass-through
- yellow requires approval
- red denied without approval
- red approved succeeds
- panic-state red denied even with approval
- payload mismatch approval rejected

---

## Phase 2.6 — Scheduler + Watchers (Deterministic Trigger Layer)

### Goal
Build deterministic trigger production for proactive behavior.

### Deliverables
- `core/scheduler/` scheduler state + tick loop (deterministic, testable)
- `core/watchers/` watcher interfaces + v1 watchers:
  - inactivity watcher
  - project continuity watcher
  - safety friction watcher (basic)
- trigger event models
- cooldown state scaffolding (basic)

### Acceptance Criteria
- Watchers read only structured inputs (ledger/prefs), not free-form LLM output
- Trigger deduplication works
- Quiet-hours suppression supported in scheduler input model
- Trigger events are ledger-logged

### Tests (minimum)
- inactivity thresholds
- quiet-hour suppression
- duplicate trigger suppression
- watcher failure isolation (one watcher fails, others continue)

---

## Phase 2.7 — Behavior Engine v1 (Derived Signals)

### Goal
Convert Event Ledger history into evidence-based behavioral signals.

### Deliverables
- `core/memory/behavior_engine.py` (or `core/behavior_engine/` if split)
- derived signal models:
  - inactivity pattern
  - repeated RED attempts
  - project stagnation
  - time-of-day engagement pattern (basic)
- evidence references to ledger events
- deletion/rebuild support (derived-state regeneration)

### Acceptance Criteria
- Derived signals are evidence-linked and timestamped
- No diagnostic/medical claims stored as facts
- Signals are explainable and reproducible from ledger inputs

### Tests (minimum)
- signal derivation from synthetic ledger events
- evidence IDs included
- rebuild behavior stable/idempotent
- no raw secret values retained in derived signals

---

## Phase 2.8 — Consent / Preferences Model

### Goal
Add explicit user configuration for proactive and safety behavior.

### Deliverables
- consent/preferences schema:
  - `proactive_enabled`
  - category opt-ins
  - quiet hours
  - daily cap
  - sensitivity level
  - panic handling preferences (where applicable)
- persistence layer (core-local storage; later migratable)
- validation + defaults

### Acceptance Criteria
- Proactive features can be globally disabled
- Category-level opt-out works
- Quiet hours and caps are enforceable inputs to scheduler/proactive engine

### Tests (minimum)
- schema validation
- defaults
- invalid values rejected
- quiet-hours normalization

---

## Phase 2.9 — Integration Adapters (Minimal Glue to Existing Runtime)

### Goal
Integrate Core pipeline into current Genesis runtime without breaking `./genesis run` / `./genesis configure`.

### Deliverables
- adapter layer mapping specialist output -> `ActionProposal`
- Core pipeline invocation in runtime path
- fallback behavior for plain text responses
- ledger event writes for runtime actions
- feature flag / gradual integration switch

### Acceptance Criteria
- Existing non-action chat replies still work
- Action execution goes through Core pathway
- No direct LLM-to-executor bypass remains for integrated actions
- Runtime remains Telegram-compatible

### Tests (minimum)
- action proposal routing
- plain text pass-through
- approval-required messaging path
- no silent RED execution

---

## Phase 3.0 — Proactive Engine v1 (Safe Nudges)

### Goal
Enable opt-in proactive interactions with deterministic triggers + cooldowns + Core gating.

### Deliverables
- `core/proactive_engine/` (or implement in `scheduler/watchers/memory` with clear interfaces)
- intervention candidate model
- deterministic scoring function v1
- cooldown manager
- quiet-hours enforcement
- category rate limits
- outcome logging (accepted/ignored/dismissed)
- optional LLM message drafting path (draft only)

### Acceptance Criteria
- No proactive actions when `proactive_enabled=False`
- Quiet hours respected
- Daily cap enforced
- Panic-state shifts behavior toward safe GREEN interventions only
- All proactive outputs still route through Action Registry / Policy / Approval

### Tests (minimum)
- scoring determinism
- cooldown/backoff behavior
- quiet-hour suppression
- panic-state intervention restrictions
- outcome logging

---

## Phase 3.1 — Adaptive Personalization v1 (Behavior-Aware Ranking)

### Goal
Make proactive suggestions personalized without changing deterministic safety rules.

### Deliverables
- preference weight model (local, per user)
- intervention outcome tracker
- deterministic score adjustments based on observed outcomes
- explainability metadata (`why this was suggested`)

### Acceptance Criteria
- Personalization affects ranking, not policy bypass
- User can reset personalization state
- Suggestions remain explainable

### Tests (minimum)
- score adjustment after accept/ignore/dismiss
- reset behavior
- no change to policy outcomes from personalization weights

---

## Phase 3.2 — Executor Isolation and Capability Boundaries

### Goal
Reduce blast radius by separating execution capabilities and scopes.

### Deliverables
- executor interfaces per capability type
- capability-level config/scopes
- command/time/resource limits where applicable
- explicit mapping from Action Registry action -> executor

### Acceptance Criteria
- Executors cannot self-authorize
- Capability scopes are explicit and testable
- Failures are isolated and logged

### Tests (minimum)
- unsupported executor action rejected
- scope mismatch rejected
- executor failure logs correctly

---

## Phase 3.3 — Browser / Social / Content Pipelines (Governed)

### Goal
Implement high-value use cases under Core safety rules.

### Use cases
1. Social content ideation -> generation -> review -> send artifact -> optional post
2. Coding project coaching -> Dev Agent patch/test/apply workflow
3. Shopping research -> compare -> cart prep -> explicit checkout approval

### Acceptance Criteria
- Drafting is GREEN
- Preparatory navigation/read actions are YELLOW
- Posting/purchasing are RED and approval-gated
- Audit trail complete

---

## Phase 3.4 — Memory Governance and User Controls

### Goal
Make behavioral memory auditable, reviewable, and deletable.

### Deliverables
- memory review APIs/UI hooks (later transport support)
- delete/redact pathways
- retention policy controls
- signal rebuild from ledger after deletion (where possible)

### Acceptance Criteria
- User can inspect and clear derived signals
- Deletion is logged
- Sensitive memory isn’t immortal by default

---

## Phase 3.5 — Multi-User / Multi-Profile Isolation (If Needed)

### Goal
Support clean separation across users/profiles/channels.

### Deliverables
- user-scoped ledger partitions
- approval scopes per user
- preference/pattern isolation
- transport identity mapping

### Acceptance Criteria
- No cross-user memory leakage
- No approval token reuse across users
- Per-user proactive settings respected

---

## Phase 4.0 — Reliability and Production Hardening

### Goal
Stabilize the platform for long-term autonomous assistance use.

### Deliverables
- recovery/replay strategy
- migration/versioning strategy for Core schemas
- performance/load tests
- observability dashboards + alerting
- kill-switch operations playbook

### Acceptance Criteria
- deterministic replay for key decision paths
- schema migration tests
- alerting for repeated failures/timeouts
- documented recovery procedures

---

## 5. Deterministic Template Pack Plan (Dev Agent Reliability)

To avoid regression from generic fallbacks, each `DETERMINISTIC` Core phase should have a template pack before prompting Dev Agent heavily.

### Existing template packs
- `event_ledger` ✅
- `action_registry` ✅
- `approval_manager` ✅

### Recommended next template packs
- `policy_engine` (Phase 2.3 regeneration safety) ✅ optional now, but recommended for consistency
- `decision_pipeline` (Phase 2.5)
- `scheduler/watchers` (Phase 2.6)
- `behavior_engine` (Phase 2.7)
- `proactive_engine` (Phase 3.0)

### Rule
If task contains `DETERMINISTIC` and no template pack exists:
- fail safe
- report unsupported deterministic phase
- do not fabricate source/test files

---

## 6. Integration Strategy (Do Not Break Existing Genesis)

The current Telegram runtime must continue to work while Core is integrated incrementally.

### Integration policy
- Add new Core features behind adapters/flags
- Keep `./genesis run` and `./genesis configure` stable
- Prefer additive integration over large refactors
- Maintain backward-compatible chat behavior for non-Core paths during transition

### Recommended rollout
1. Implement Core modules + tests
2. Add runtime adapter layer
3. Route a small set of actions through Core
4. Expand action coverage incrementally
5. Remove legacy bypasses only after tests + observability confirm parity

---

## 7. Test and Quality Gates Per Phase

Each phase is considered complete only when:

1. module tests exist
2. `python3 -m unittest discover -s core/tests -v` passes
3. deterministic behavior is verified for policy-related paths
4. no RED bypass path is introduced
5. docs are updated (`status`, contracts, examples)

Recommended additional gate (when runtime integration starts):
- minimal end-to-end Telegram integration test scenario with mocked executors

---

## 8. Success Metrics (Program-Level)

Genesis implementation is on track if:

- Core decisions are deterministic and auditable
- RED actions never execute silently
- Proactive nudges are useful without becoming spammy
- Behavior adaptation improves relevance without reducing safety
- Dev Agent implementation drift decreases (fewer broken patches / placeholder regressions)

---

## 9. Immediate Next Actions (Practical)

### Next implementation target
**Phase 2.5 — Decision Pipeline Gateway**

### Immediate preparation tasks
1. Add deterministic template pack for `decision_pipeline`
2. Define `ActionProposal` / `PipelineResult` canonical dataclasses
3. Define required ledger event types for pipeline stages
4. Add core tests for green/yellow/red + panic + approvals
5. Integrate via adapter path (not full runtime rewrite)

---

## 10. Final Planning Principle

Genesis should grow in this order:

1. **Governance first**
2. **Observability second**
3. **Adaptation third**
4. **Autonomy last**

This order preserves user trust while enabling the long-term vision:

a proactive, behavior-aware personal operating system that is helpful, safe, and auditable.

---
