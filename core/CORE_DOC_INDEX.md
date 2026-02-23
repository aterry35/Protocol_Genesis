# CORE_DOC_INDEX.md
_Last updated: 2026-02-23_

## 0. Purpose

This file defines the **canonical terms** used across Genesis Core design documents.

It is the shared vocabulary for:

- architecture discussions
- implementation planning
- Codex/Dev Agent patch prompts
- code review and testing

When there is ambiguity, **this document is the source of truth** for terminology.

---

## 1. Canonical Terms

### 1.1 Core

**Core** is the deterministic governance layer of Genesis.

Core is responsible for:

- closed-world action validation (Action Registry)
- deterministic risk/policy decisions (Policy Engine)
- approval token issuance/verification (Approval Manager)
- append-only event logging (Event Ledger)
- proactive scheduling/cooldowns/watchers
- behavioral signal storage and safety gating

Core is **not** the LLM itself and must not depend on free-text LLM reasoning to make execution decisions.

Core is the system’s **kernel / constitution**, not a chat agent.

---

### 1.2 Cognitive Layer

The **Cognitive Layer** is the reasoning/proposal layer of Genesis.

It includes:

- Coordinator routing logic (LLM-driven)
- Specialist agents (content, dev, concierge, etc.)
- LLM-based planning and drafting
- behavior interpretation proposals (if used)

The Cognitive Layer may:

- produce drafts
- propose `ActionProposal`s
- generate summaries/plans/intervention wording

The Cognitive Layer may **not**:

- execute side effects directly
- override Core policy
- bypass approvals

In short:
- **Cognitive Layer proposes**
- **Core decides**
- **Executors act**

---

### 1.3 Proactive Engine

The **Proactive Engine** is the Core subsystem that decides **when and how Genesis should proactively engage the user**.

It is a deterministic trigger + scheduling + cooldown system that:

- detects inactivity/deadlines/stagnation/safety signals
- scores intervention candidates
- applies cooldowns, quiet hours, and rate limits
- routes approved interventions through Core policy/approval flow

The Proactive Engine may use an LLM to **draft wording**, but not to decide whether to send.

Typical outputs:

- GREEN draft nudges (safe suggestions)
- YELLOW preparatory reads (if approved/pre-consented)
- RED actions only via explicit user approval

---

### 1.4 Behavior Engine

The **Behavior Engine** is the Core subsystem that derives **behavioral patterns/signals** from evidence in the Event Ledger.

It is responsible for:

- turning raw events into structured pattern facts/signals
- producing evidence-based behavioral observations
- supporting proactive triggers and safety friction

Examples of derived outputs:

- inactivity pattern
- project stagnation pattern
- repeated RED attempts in short window
- urgency/impulsivity signal
- productive time-of-day pattern

Constraints:

- evidence-based (linked to ledger events)
- reviewable
- deletable
- non-diagnostic (no medical claims)

The Behavior Engine informs Core decisions but does not directly execute actions.

---

### 1.5 Executors

**Executors** are capability adapters that perform real-world actions after Core approval.

Examples:

- Telegram sender
- file send/write adapters
- Google Calendar/Gmail adapters
- browser automation adapters
- social posting adapters
- Dev Agent patch applier

Executor properties:

- narrow scope
- schema-validated inputs
- explicit risk-tier mapping via Action Registry
- audit logging of start/result/failure
- no policy authority

Executors must never decide:

- whether an action is allowed
- whether approval is required
- whether panic-state overrides apply

Those decisions belong to Core.

---

## 2. Relationship Model (Canonical)

```text
User / Transport
      |
      v
Cognitive Layer (LLM proposals, drafts, plans)
      |
      v
Core (deterministic governance + memory + approvals + scheduling)
      |
      v
Executors (side effects / adapters)
      |
      v
External systems (files, web, email, social, calendar, etc.)
```

Canonical rule:

- **No executor path bypasses Core**
- **No cognitive proposal executes directly**

---

## 3. Term Boundaries (to avoid confusion)

### 3.1 “Core” vs “Brain”

Do not use “brain” to mean the LLM.

If “brain” is used in product language, it refers to the combined behavior of:

- Core (governance + memory + policy)
- Cognitive Layer (reasoning + proposals)

In implementation discussions, prefer precise terms:

- `Core`
- `Cognitive Layer`
- `Behavior Engine`
- `Proactive Engine`
- `Executors`

---

### 3.2 Behavior Engine vs Proactive Engine

They are related but different:

- **Behavior Engine** = observes/derives patterns
- **Proactive Engine** = decides when to engage and how to schedule interventions

Behavior Engine produces signals.
Proactive Engine consumes signals.

---

### 3.3 Policy Engine vs Proactive Engine

- **Policy Engine** determines whether an action is allowed / approval-gated / blocked.
- **Proactive Engine** decides whether to create an intervention candidate in the first place.

Even proactive actions still flow through Policy Engine.

---

## 4. Document Map (Current Core Docs)

Primary docs:

- `core_architecture.md` — Core purpose, modules, and roadmap
- `core_decision_flow.md` — deterministic action pipeline
- `core_security_model.md` — threat model, trust boundaries, security guarantees
- `core_proactive engine.md` — proactive trigger/cooldown/intervention design
- `CORE_DOC_INDEX.md` — canonical terminology and definitions (this file)

Note:
- `core_proactive engine.md` currently includes a space in the filename.
- Recommended future rename: `core_proactive_engine.md` (tooling-friendly).

---

## 5. Prompting Guidance for Dev Agent / Codex

When creating Core modules, prompts should reference canonical terms explicitly.

Examples:

- “Implement `Behavior Engine` signal derivation, not proactive sending.”
- “Integrate with `Core` policy flow; no direct executor calls.”
- “Add an `Executor` adapter only; do not embed policy logic in the adapter.”

This reduces drift and avoids accidental architecture violations.

---

## 6. Canonical Summary

- **Core** = deterministic governor (kernel / constitution)
- **Cognitive Layer** = LLM reasoning/proposal layer
- **Behavior Engine** = evidence-based pattern derivation
- **Proactive Engine** = trigger + scheduling + cooldown + intervention pipeline
- **Executors** = constrained side-effect adapters

This separation is the foundation for building Genesis into a proactive behavioral system that remains safe, auditable, and trustworthy.

---
