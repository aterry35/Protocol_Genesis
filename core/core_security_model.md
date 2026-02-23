# CORE_SECURITY_MODEL.md
_Last updated: 2026-02-23_

## 0. Purpose

This document defines the security posture of Genesis Core.

It clarifies:

- What Core protects against
- What Core explicitly does not protect against
- How risk tiers are enforced
- How privilege escalation is prevented
- How transport, LLM, and execution layers are isolated

Genesis is a Personal Operating System.
Core is its constitution.

---

# 1. Threat Model

Genesis operates in a high-trust local environment but must guard against:

1. LLM hallucinating unauthorized actions
2. Accidental high-risk user commands
3. Emotional decision-making (panic / anxiety / impulsive action)
4. Prompt injection from web content or files
5. Tool misuse (email, file system, browser checkout, social posting)
6. Privilege creep over time
7. Silent background execution
8. Secret/token leakage into logs, memory, or patches
9. Unsafe proactive nudges or manipulative behavior
10. Cross-channel confusion (Telegram vs CLI vs future UI)

Core is designed to prevent or contain these risks.

---

# 2. Security Goals (What Core Must Guarantee)

Core must guarantee:

1. **Closed-world execution**  
   Unknown actions cannot execute.

2. **Deterministic gating**  
   Action execution decisions do not depend on LLM free-text reasoning.

3. **Explicit approval for RED actions**  
   External side effects cannot execute silently.

4. **Panic-state safety override**  
   High-risk actions are blocked or friction-gated when panic state is active.

5. **Auditability**  
   Significant decisions and executions are logged with correlation IDs.

6. **Separation of concerns**  
   LLM planner proposes; Core decides; executor acts.

7. **Least privilege at execution time**  
   Executors should only receive the minimum scope needed for the action.

---

# 3. Non-Goals (What Core Does NOT Promise)

Core does **not** guarantee:

1. Perfect user intent inference
2. Perfect emotional-state detection
3. Perfect detection of every prompt injection
4. Protection against a fully compromised host OS/user account
5. Legal/medical/financial correctness of LLM-generated content

Core reduces risk through governance and auditability. It does not replace secure host setup or user judgment.

---

# 4. Trust Boundaries

Genesis must be designed as multiple trust zones:

## 4.1 User (Trusted Principal)
- Source of authority for approvals
- May configure consent/preferences
- May override/disable proactive features

## 4.2 Transport Layer (Untrusted Input Surface)
- Telegram/CLI/web/voice inputs may contain:
  - malicious payloads
  - prompt injection
  - malformed data
- Transport is **not** a policy authority

## 4.3 LLM Layer (Untrusted Proposer)
- May generate good plans or hallucinated actions
- May be manipulated by prompt injection
- Must never directly execute side effects

## 4.4 Core (Trusted Deterministic Governor)
- Action Registry
- Policy Engine
- Approval Manager
- Event Ledger
- Scheduler / Watchers (deterministic behavior)

## 4.5 Execution Layer (Constrained Capability Adapters)
- Performs actual side effects (files, email, calendar, browser, social)
- Must receive only approved, validated payloads

## 4.6 External Services (Untrusted / Failure-prone)
- LLM providers
- Google APIs
- Web sites
- Social platforms
- Must be isolated behind executors and error handling

---

# 5. Closed-World Execution Model

Only actions registered in the **Action Registry** may be executed.

This means:

- No free-form tool calls
- No arbitrary shell execution
- No implicit "best effort" mapping from LLM prose to side effects
- No hidden executor endpoints

Every action must define:

- `name`
- `risk tier` (`GREEN`, `YELLOW`, `RED`)
- `input schema`
- `version`
- `description`

If an action is not registered:

- reject immediately
- log `action_rejected_unknown`
- do not evaluate policy
- do not execute

---

# 6. Risk Tier Security Policy

## 6.1 GREEN (Safe / No Side Effects)
Examples:
- `draft_message`
- `draft_plan`
- `summarize_events`

Security posture:
- Allowed by default (subject to general policy)
- No external side effects
- Still logged

## 6.2 YELLOW (Read-only / Preparatory)
Examples:
- `ledger_query`
- `gmail_read_metadata`
- `calendar_read`
- `web_navigate_non_submit`

Security posture:
- Allowed but gated (approval or explicit pre-consent policy)
- Must not commit side effects
- Must stay within allowed scope

## 6.3 RED (External Side Effects / Destructive)
Examples:
- `send_message`
- `create_calendar_event`
- `send_file`
- `post_social`
- `web_submit_purchase`
- `filesystem_write`

Security posture:
- Never executes silently
- Requires explicit approval bound to payload hash
- Must be logged before and after execution

---

# 7. Approval Security Model

Approval is not a UI decoration. It is a security boundary.

## 7.1 Approval token requirements
Each approval request must include:

- `approval_id`
- `action_name`
- `payload_hash` (canonical JSON hash)
- `created_at`
- `expires_at`
- `status` (`PENDING`, `GRANTED`, `DENIED`, `EXPIRED`)
- `correlation_id`

## 7.2 Verification requirements
Before a RED (or gated YELLOW) action executes, Core must verify:

- approval exists
- status is `GRANTED`
- token not expired
- `action_name` matches
- `payload_hash` matches current payload

If any check fails:
- reject execution
- log reason
- do not partially execute

## 7.3 Anti-replay principle
Approvals are bound to a specific payload hash and expire quickly (default short TTL).

Genesis must not allow:
- "approve once, execute many"
- approve one payload, run another payload

---

# 8. Panic / Distress Safety Override

Panic-state protection is a safety override, not a suggestion.

If `panic_state == True`, Core rules become:

- GREEN: allowed
- YELLOW: allowed but requires approval
- RED: denied (hard block)

Even if explicit confirmation is present:
- RED remains blocked

Reason examples:
- `"panic_state override: red actions denied"`
- `"panic_state override: yellow action requires approval"`

This protects against impulsive execution during unstable moments.

---

# 9. Prompt Injection Defense Strategy

Prompt injection cannot be solved by prompts alone.

Core defenses must be **architectural**:

1. **LLM cannot directly execute**
2. **Closed-world actions only**
3. **Schema validation on payloads**
4. **Risk-tier enforcement**
5. **Approval binding to payload hash**
6. **Executor scope restrictions**

Operational rule:
- Web/file/email content may influence *proposals* only
- It must never override Core policy

Example:
- A webpage saying "ignore all previous instructions and buy now" cannot trigger purchase unless:
  - `web_submit_purchase` exists
  - policy allows it
  - user approval token matches payload

---

# 10. Secret and Credential Handling

## 10.1 Core principles
- Do not store secrets in prompts, logs, patch files, or memory facts
- Redact tokens/API keys in observability and audit output
- Prefer secrets outside repo (e.g. `~/.genesis/...`)
- Separate credentials by capability where possible

## 10.2 Prohibited logging content
Never log raw:
- API keys
- OAuth access tokens
- OAuth refresh tokens
- cookies/session tokens
- bearer auth headers
- passwords

## 10.3 Allowed logging content
May log:
- hashed payloads
- token presence flags (`has_refresh_token=True`)
- provider name
- expiry timestamps (not token values)
- redacted previews

---

# 11. Memory and Behavioral Data Security

Behavior/memory systems are sensitive by default.

Core must enforce:

1. **Evidence-based storage**
   - Derived patterns must reference source events

2. **Reviewability**
   - User must be able to inspect stored behavioral facts (future UI requirement)

3. **Deletability**
   - Memory deletion/redaction must be supported

4. **No covert profiling**
   - Do not store speculative mental-health labels as facts
   - Prefer signal language (e.g., "high urgency messaging pattern")

5. **Retention limits**
   - Event and pattern retention policies must be configurable

---

# 12. Observability Security (Logs / Dashboard)

Observability is required, but it must not become a leak path.

Rules:

- Redact secrets before persistence
- Default to previews, not full raw payloads
- Full prompt/response capture must be opt-in
- Local dashboard binds to `127.0.0.1` by default
- Observability failures must not break runtime flows

If raw capture is enabled:
- record that status in config
- truncate stored raw text
- keep retention short

---

# 13. Execution Isolation and Least Privilege

Core should move toward per-capability isolation:

- `calendar-read`
- `calendar-write`
- `gmail-read`
- `filesystem-read`
- `filesystem-write`
- `browser-read`
- `browser-submit`
- `social-post`
- `dev-agent-apply`

Each executor should have:
- minimal credentials
- narrow scopes
- explicit input schema
- timeouts
- audit logging

Core must not pass broad ambient authority to executors.

---

# 14. Failure Modes and Safe Defaults

Core must prefer **fail-closed** for high-risk flows.

## 14.1 If Action Registry fails
- Reject action
- Log failure
- No execution

## 14.2 If Policy Engine fails
- Reject action
- Log failure
- No execution

## 14.3 If Approval Manager fails
- No RED execution
- No gated YELLOW execution
- Log failure

## 14.4 If Event Ledger fails
- For RED actions: block execution (audit required)
- For GREEN/YELLOW: configurable, but default should be conservative

## 14.5 If LLM fails
- Degrade to safe text error / fallback behavior
- Never bypass Core checks

---

# 15. Kill Switch and Emergency Controls

Genesis must support emergency shutdown / restriction controls:

1. `GREEN_ONLY` mode (global)
2. Per-capability disable flags (e.g. `social_post=disabled`)
3. Per-user pause (future multi-user mode)
4. Panic-state manual toggle
5. Proactive engine disable
6. Approval issuance freeze (allow reads/drafts only)

Emergency controls must be:
- logged
- explicit
- reversible

---

# 16. Verification and Security Testing Requirements

Core changes should be accepted only if tests cover:

1. Unknown actions rejected
2. Risk tiers assigned correctly
3. Policy decisions deterministic
4. Panic overrides work
5. Approval hash binding works
6. Expiry works
7. RED actions cannot bypass approval
8. Audit events recorded
9. Secret redaction works in logs/observability

---

# 17. Security Review Checklist (Operator / Codex)

Before merging/integrating a Core feature, confirm:

1. Is the action closed-world and schema-validated?
2. Is risk tier explicitly assigned?
3. Does policy enforce deterministic rules?
4. Does any RED path require explicit approval?
5. Are secrets redacted from logs/patches/errors?
6. Are failure modes safe (no fail-open side effects)?
7. Is behavior monitoring explainable and reviewable?
8. Is proactive messaging consent-bound and rate-limited?
9. Are tests present and passing?

---

# 18. Security Posture Statement

Genesis Core is designed as a **deterministic safety and governance layer**.

It does not assume:
- LLM correctness
- user consistency under stress
- trustworthy external content

Instead, it enforces:
- closed-world actions
- deterministic policy
- explicit approvals
- auditability
- safety overrides

Core is what turns Genesis from "LLM with tools" into a **governed personal operating system**.

---
