# CORE_ARCHITECTURE.md
_Last updated: 2026-02-23_

## 0. Summary

**Genesis** (formerly Protocol_Gemini) is a **Multi-Agent Personal Operating System** designed to act as a proactive, loyal, and autonomous personal staff. It bridges the gap between LLMs and real-world utility using a **Coordinator → Specialist** architecture.

This document defines the **Genesis Core Engine ("Core")** — a deterministic governance and memory layer that acts as the system’s **brain**:

- Monitors and models **user behavior patterns** over time
- Detects risky states like **panic / anxiety / impulsivity**
- Adds **structured friction** before high-risk actions
- Enables proactive **supportive conversations** and nudges
- Governs all capability execution (email/calendar/web/files/social)

Core is **transport-agnostic** (Telegram, CLI, future web/voice) and **model-agnostic** (Codex/OpenAI/etc). LLMs can propose actions, but **Core decides what is allowed** and what requires explicit approval.

---

## 1. Why Core Exists

### 1.1 The gap Genesis started to bridge
Genesis originally connected:
- LLM reasoning
- to real-world actions (files, calendar, email, web navigation, etc.)

### 1.2 The new gap Core bridges
Real-world action systems fail when:
- Users act emotionally (panic, anxiety, impulsive spending/trading)
- Users are inconsistent (start/stop cycles, disappear for days)
- LLMs are allowed to execute without strong governance
- Proactive automation becomes spammy, unsafe, or untrusted

**Core is added to make Genesis reliable, honest, and safe**:
- Memory and pattern tracking
- Governance and policy enforcement
- Approval gating for high-risk actions
- Proactive behavior that is respectful and consent-bound

---

## 2. Design Principles (Non-Negotiable)

1. **Deterministic core**  
   Core decisions must not depend on LLM free-text reasoning.

2. **Closed-world actions**  
   The system must execute only known, registered actions.

3. **Risk-tier governance**  
   Every action has an explicit risk tier:
   - GREEN: safe suggestions (no side effects)
   - YELLOW: preparatory / read-only / requires approval gate or consent configuration
   - RED: external side effects (always needs explicit confirmation)

4. **Append-only auditability**  
   All significant events must be logged to an append-only ledger.

5. **Panic-state protection**  
   If the system detects or is told the user is in panic/anxiety:
   - block RED actions
   - require approval for YELLOW
   - allow only GREEN

6. **Transport-agnostic**  
   Telegram is a channel, not the architecture.

7. **Execution separation**  
   Planner (LLM) must not directly execute side effects. Core mediates.

---

## 3. High-Level Architecture

### 3.1 Layers

**Transport Layer (channels)**
- Telegram (current)
- CLI/local (current)
- Future: web, voice, mobile

**Coordinator–Specialist Layer (LLM orchestration)**
- Coordinator routes tasks
- Specialists generate drafts, plans, proposals, tool-intents

**Core Engine (governance brain)**
- Event Ledger (truth)
- Action Registry (closed-world actions)
- Policy Engine (deterministic decision rules)
- Approval Manager (explicit confirmation tokens)
- Scheduler + Watchers (proactive triggers)
- Memory / Pattern Store (derived from ledger)

**Execution Layer (capability adapters)**
- Google (Gmail/Calendar)
- Web access (shopping/browsing)
- File/PC control (search/send/read/write)
- Social posting (draft + approval; no silent posting)
- Project development agent (Dev Agent / patch pipeline)

### 3.2 Core-mediated action flow

1. User message arrives (Telegram/CLI/etc)
2. Coordinator chooses specialist / plan
3. Specialist proposes:
   - response text OR
   - an **ActionProposal** (action_name + payload)
4. Core processes proposal:
   - validate action exists (Action Registry)
   - evaluate risk rules (Policy Engine)
   - request approval if required (Approval Manager)
5. If approved, executor runs action
6. All steps log events into Event Ledger

---

## 4. Core Modules and Responsibilities

> Core lives under `/core/` and does not modify `./genesis run` or `./genesis configure` unless explicitly integrated.

### 4.1 Event Ledger (Phase 2.1 ✅)
**Goal:** immutable append-only record of what happened.

- Stores:
  - inbound user messages (metadata + sanitized)
  - action proposals
  - policy decisions
  - approvals granted/denied/expired
  - action execution results
  - behavior signals (panic_state, inactivity, etc.)
- Optional: tamper-evident hash chain

**Why it matters:**  
Behavior monitoring must be evidence-based. Ledger is the source of truth.

---

### 4.2 Action Registry (Phase 2.2 ✅)
**Goal:** closed-world list of allowed actions + schemas + risk tiers.

- Blocks unknown actions
- Validates payload structure and types
- Assigns risk tier (GREEN/YELLOW/RED)

**Examples of actions:**
- GREEN:
  - `draft_message`
  - `draft_plan`
  - `summarize_events`
- YELLOW:
  - `ledger_query`
  - `gmail_read_metadata`
  - `calendar_read`
  - `web_navigate` (non-submit)
- RED:
  - `send_message`
  - `create_calendar_event`
  - `send_file`
  - `post_social`
  - `web_submit_purchase`
  - `filesystem_write`

---

### 4.3 Policy Engine (Phase 2.3 ✅)
**Goal:** deterministic evaluation of whether action may proceed.

Rules:
- GREEN: allowed, no approval
- YELLOW: allowed, requires approval (or requires pre-consent)
- RED: denied unless explicit confirmation
- Panic state overrides:
  - GREEN allowed
  - YELLOW allowed but requires approval
  - RED denied even with confirmation

**Why it matters:**  
Core becomes the "brain" that prevents emotional or impulsive execution.

---

### 4.4 Approval Manager (Phase 2.4 ✅)
**Goal:** explicit confirmations bound to payload + TTL.

- Issues ApprovalRequest:
  - approval_id
  - payload hash
  - expiry
  - status (PENDING/GRANTED/DENIED/EXPIRED)
- Verification ensures:
  - correct action_name
  - matching payload hash
  - not expired
  - granted status

**Why it matters:**  
Makes high-risk actions auditable and user-controlled.

---

### 4.5 Scheduler + Watchers (Planned)
**Goal:** proactive behavior driven by triggers, not constant spam.

Watchers observe the Event Ledger and external signals:
- inactivity windows
- repeated anxiety/panic signals
- repeated impulsive actions
- deadlines from calendar
- project stagnation
- content posting gaps (if enabled by user)

Scheduler enforces:
- quiet hours
- rate limits
- cooldowns
- escalation limits

All proactive actions are still routed through:
**Action Registry → Policy Engine → Approval Manager → Executor**

---

### 4.6 Behavior & Pattern Engine (Planned)
**Goal:** link Core to “user behavior monitoring system”.

The Behavior Engine:
- reads Event Ledger events
- derives **pattern facts** with evidence:
  - "tends to panic after losses"
  - "stops using Genesis after 3 days"
  - "impulsive spending during late-night sessions"
  - "productive when prompted with small tasks"
- generates **interventions** as proposals:
  - ask clarifying questions
  - suggest delay / cooldown
  - suggest safer alternative
  - propose small project tasks
  - propose content ideas

**Critical:**  
Behavior inference must be:
- evidence-based
- timestamped
- reviewable
- deletable by user

---

## 5. Linking Core to Genesis Capabilities

Core governs how Genesis uses tools for real-world work:

### 5.1 Project development (Dev Agent)
- Dev Agent proposes patches, diffs, tests
- Core enforces:
  - file scope (core-only default)
  - approval required if touching outside `core/`
  - audit logging (patch_id, tests, files changed)

### 5.2 Social media content creation
- GREEN:
  - generate post drafts, hashtags, thumbnail ideas
- YELLOW:
  - open browser to prepare a post, collect metadata
- RED:
  - actually posting content (must require explicit approval every time)

### 5.3 Google tools (Gmail + Calendar)
- YELLOW:
  - read metadata, list emails/events
  - propose replies and event payload drafts
- RED:
  - create calendar event
  - send email (if implemented)
  - any write action requires confirmation token

### 5.4 Web access for shopping
- GREEN:
  - research summaries, compare options
- YELLOW:
  - navigate/search, build a cart draft
- RED:
  - checkout/purchase (always explicit confirmation)

### 5.5 File control / PC control
- YELLOW:
  - search files, preview metadata
- RED:
  - send files externally
  - write/modify/delete files
  - any sensitive path scope requires explicit approval

---

## 6. Ultimate Goal

Genesis aims to become a **Personal Operating System** that is:

- **Proactive** (nudges you back into your goals)
- **Loyal** (aligned to your stated intentions)
- **Safe** (cannot silently do harmful things)
- **Honest** (will block actions when you’re in a bad state)
- **Auditable** (you can review exactly what happened and why)

Core is the thing that makes this possible.

Without Core, Genesis is “an LLM with tools.”  
With Core, Genesis becomes **a governed behavioral assistant** you can trust.

---

## 7. Implementation Roadmap (Core → Integration)

### Completed (Core foundations)
- Phase 2.1 Event Ledger ✅
- Phase 2.2 Action Registry ✅
- Phase 2.3 Policy Engine ✅
- Phase 2.4 Approval Manager ✅

### Next (Core completeness)
- Phase 2.5 Decision Pipeline (single gateway)
- Phase 2.6 Scheduler + Watchers
- Phase 2.7 Pattern Engine v1 (derived state)
- Phase 2.8 Consent / Preferences model
- Phase 2.9 Integration adapters (minimal glue to existing runtime)

---

## 8. Rules for Codex Review (Quality Gate)

Codex should validate:

1. Core is isolated under `/core/`
2. Core tests are comprehensive and passing
3. Action Registry is truly closed-world
4. Policy decisions are deterministic
5. Approval tokens bind payload + expire
6. No side-effect execution bypass exists
7. Proactive engine respects quiet hours + rate limits + opt-in
8. All writes/logging go through ledger with correlation IDs
9. No secrets are logged, and memory is scrubbed/redactable

---

## 9. What Happens After Core Is Ready

When Core is stable, Genesis becomes:

- a system that can assist with:
  - projects
  - communication
  - planning
  - content creation
  - shopping research
  - execution of tasks

…but always with:
- clear safety boundaries
- explicit approvals
- behavior-aware protection
- strong auditability

Core is the bridge between:
**LLM intelligence** and **real-world trust**.

---