# CORE_PROACTIVE_ENGINE.md
_Last updated: 2026-02-23_

## 0. Purpose

This document defines the **Proactive Engine** inside Genesis Core.

It explains:

- how Genesis decides when to proactively engage
- how inactivity / behavioral signals are detected
- how interventions are scored and rate-limited
- how panic/anxiety signals affect proactive behavior
- how Core ensures proactive actions remain safe and respectful

The Proactive Engine is **not** a free-form chatbot.
It is a deterministic trigger + gating + scheduling system that may ask LLMs to draft suggestions, but all actions remain governed by Core.

---

# 1. Design Intent

Genesis should feel:

- supportive
- useful
- timely
- non-spammy
- safety-aware

The Proactive Engine exists to convert:

- behavior patterns
- inactivity windows
- deadlines
- user goals
- recurring failure loops

into **respectful interventions** that help the user move forward.

---

# 2. Non-Negotiable Principles

1. **Consent-bound proactivity**
   - No proactive mode without user opt-in (global and per-domain).

2. **Deterministic triggering**
   - Trigger criteria and cooldowns must be rule-based, not LLM guesswork.

3. **LLM as drafter only**
   - LLM may draft intervention wording; it does not decide whether to send.

4. **Core-gated actions**
   - All proactive actions go through:
     `ActionRegistry -> PolicyEngine -> ApprovalManager (if required) -> Executor`

5. **Respectful defaults**
   - Quiet hours, caps, and cooldowns are mandatory.

6. **Evidence-based behavior signals**
   - Pattern-derived triggers must reference ledger evidence.

7. **No diagnosis**
   - Genesis may infer distress/overload signals for safety gating, but must not present medical diagnoses.

---

# 3. Proactive Engine Scope

## 3.1 In scope
- Inactivity nudges
- Project continuity nudges
- Deadline reminders
- Gentle safety friction (delay/cooldown prompts)
- Suggesting next steps
- Behavior-aware task chunking

## 3.2 Out of scope (for now)
- Medical/mental-health diagnosis
- Emergency intervention automation
- Unapproved external messaging on the user’s behalf
- Unbounded autonomous goal pursuit

---

# 4. Inputs to the Proactive Engine

The Proactive Engine reads from Core-managed sources only.

## 4.1 Event Ledger (primary truth source)
Examples:
- user messages
- action proposals
- policy decisions
- approvals
- executions
- failures
- prior interventions

## 4.2 Pattern Engine (derived signals)
Examples:
- inactive for N hours/days
- repeated unfinished tasks
- late-night high-urgency messages
- repeated RED attempts blocked
- project stagnation patterns

## 4.3 Scheduler state
- next eligible run
- cooldown windows
- quiet hours
- category rate limits

## 4.4 External signal adapters (optional, gated)
- calendar deadlines
- unread counts (metadata only)
- project task queues

These inputs must be sanitized and scoped before use.

---

# 5. Core Proactive Concepts

## 5.1 Trigger
A deterministic condition that indicates a proactive opportunity.

Examples:
- `inactivity_24h`
- `deadline_soon`
- `project_stagnation_7d`
- `repeated_red_attempts_1h`

## 5.2 Candidate Intervention
A proposed proactive action before policy evaluation.

Examples:
- draft supportive check-in message
- suggest micro-task
- summarize pending items
- remind about a deadline

## 5.3 Intervention Plan
A structured, Core-reviewed object that includes:
- trigger reason
- proposed action name
- payload
- risk tier (derived via ActionRegistry)
- score
- cooldown key
- policy outcome

## 5.4 Intervention Outcome
How the user responded:
- accepted
- ignored
- dismissed
- annoyed/negative feedback
- converted into task completion

This feeds future scoring and cooldowns.

---

# 6. Proactive Engine Architecture

## 6.1 Components

1. **Watchers**
   - produce trigger events from ledger + signals

2. **Trigger Evaluator**
   - validates trigger conditions and deduplicates repeated signals

3. **Intervention Scorer**
   - deterministic scoring of candidate usefulness / urgency

4. **Cooldown Manager**
   - enforces global/category/user cooldowns

5. **Message Drafting (optional LLM)**
   - drafts wording only after a candidate is approved to draft

6. **Policy Gateway**
   - ActionRegistry + PolicyEngine + ApprovalManager

7. **Execution Adapter**
   - sends message / creates reminder etc., only if allowed

8. **Outcome Tracker**
   - logs intervention result and updates pattern signals

---

# 7. Watchers (Deterministic Triggers)

Watchers should be small, testable, and deterministic.

## 7.1 Inactivity Watcher
Produces triggers like:
- `idle_6h`
- `idle_24h`
- `idle_72h`

Inputs:
- last user interaction timestamp
- quiet hours
- consent settings
- current active task/project context (if known)

## 7.2 Deadline Watcher
Produces:
- `deadline_24h`
- `deadline_2h`
- `missed_deadline`

Inputs:
- calendar metadata / project due dates
- user timezone

## 7.3 Project Continuity Watcher
Produces:
- `project_stagnation`
- `abandoned_flow_detected`

Signals:
- started but no follow-up activity
- repeated planning without execution

## 7.4 Safety Friction Watcher
Produces:
- `high_red_attempt_rate`
- `panic_state_active`
- `nighttime_impulsive_pattern`

This watcher should influence policy/cooldowns and message tone.

---

# 8. Intervention Categories (with Risk Intent)

Proactive interventions must map to known action types.

## 8.1 GREEN interventions (default)
- `draft_message`
- `draft_plan`
- `summarize_events`

Examples:
- “Want to continue the project we started yesterday?”
- “I can suggest 3 content topics.”
- “You’ve been inactive on the coding task; want a 10-minute next step?”

## 8.2 YELLOW interventions
- read/prep actions to build better suggestions
- should require approval or pre-consent

Examples:
- `ledger_query`
- `calendar_read`
- `gmail_read_metadata`

## 8.3 RED interventions
Rare and highly constrained.

Examples:
- `send_message`
- `post_social`
- `create_calendar_event`

Rules:
- never silent
- explicit user approval every time
- proactive engine must not bypass normal approval flow

---

# 9. Scoring Model (Deterministic)

Intervention scoring should be rule-based and explainable.

## 9.1 Example scoring factors
- `trigger_urgency` (deadline proximity)
- `recency_penalty` (recent interventions)
- `user_preference_boost` (user opted into this category)
- `negative_feedback_penalty`
- `quiet_hour_penalty` (often hard-block)
- `panic_state_modifier`
- `time_of_day_fit`
- `project_importance_weight`

## 9.2 Output
A score and disposition:
- `send_candidate`
- `defer`
- `suppress`

Every score decision should be reproducible from inputs.

---

# 10. Cooldowns, Quiet Hours, and Backoff

This is the difference between "helpful" and "spammy."

## 10.1 Required controls
- global daily proactive cap
- per-category cooldown (content/project/safety/reminders)
- per-trigger cooldown (e.g., `idle_24h`)
- quiet hours (local timezone)
- do-not-disturb / pause mode

## 10.2 Backoff rules
- ignored intervention -> increase cooldown
- explicit dismissal -> stronger cooldown
- negative sentiment (“stop”, “not now”) -> temporary suppression
- positive response/completion -> allow future nudges but not immediate repeat

## 10.3 Escalation caps
For the same incident:
- maximum number of retries
- maximum escalation level
- no infinite loops

---

# 11. Panic / Distress-Aware Proactive Behavior

When panic/distress signals are active:

Allowed proactive behavior should shift:

- Prefer GREEN supportive prompts
- Avoid pressure/urgency wording
- Avoid any RED suggestions
- Increase cooldowns
- Offer grounding / delay suggestions (if configured)

Examples:
- “Want to pause and review options before acting?”
- “I can summarize the situation and suggest a smaller next step.”

The Proactive Engine must not:
- diagnose
- shame
- manipulate
- override explicit user stop requests

---

# 12. LLM Role in Proactive Engine (Constrained)

LLMs may be used for:
- drafting message wording
- generating topic ideas
- formatting a plan or summary

LLMs may **not** be used for:
- deciding whether to trigger
- bypassing cooldowns
- overriding risk tiers
- overriding panic-state policy

LLM outputs are proposals only and must be routed through Core.

---

# 13. Consent and Preferences Model (Required)

Proactive functionality must be explicit and configurable.

Minimum preferences:

- `proactive_enabled` (global)
- category opt-ins:
  - project coaching
  - content ideas
  - scheduling nudges
  - safety nudges
- quiet hours
- daily cap
- sensitivity level (light / normal / high)

The Proactive Engine should default to **off** until user enables it.

---

# 14. Event Logging (Auditability)

Every proactive step must be logged to the Event Ledger.

Recommended event types:
- `trigger_detected`
- `trigger_suppressed`
- `intervention_candidate_created`
- `intervention_scored`
- `intervention_deferred`
- `intervention_sent`
- `intervention_approval_requested`
- `intervention_approval_granted`
- `intervention_approval_denied`
- `intervention_result_recorded`

Each should include:
- timestamp
- correlation_id
- trigger type
- cooldown key
- score / disposition
- action_name (if any)
- payload hash (not raw secrets)

---

# 15. Metrics (to Prevent Drift and Spam)

The Proactive Engine should track:

- proactive messages/day
- acceptance rate
- ignore rate
- dismissal rate
- negative feedback rate
- conversion rate (did a useful action happen after nudge?)
- false-positive rate (user says “not relevant”)
- time-to-response after nudge

These metrics must be used to tune thresholds and cooldowns.

---

# 16. Example Flows (Your Use Cases)

## 16.1 Social Content Nudge
Trigger:
- content gap detected (no content work in 7 days)

Intervention:
- GREEN `draft_message`:
  - “How about creating social content today? I can suggest 3 topics.”

If user accepts:
- Genesis routes to content specialist
- draft scripts/assets generated
- final files sent to user (RED `send_file` if external send path is used -> approval required)
- posting stays RED and requires explicit confirmation

## 16.2 Coding Project Activation
Trigger:
- project stagnation (planned but no patch/apply activity for N days)

Intervention:
- GREEN `draft_plan`:
  - “Want to continue your project? I can give a 15-minute task.”

If user agrees:
- Dev Agent prepares patch/test proposal
- apply remains approval-gated

## 16.3 Anxiety / Impulsive Decision Pattern
Trigger:
- repeated RED attempts + panic-state signals

Intervention:
- GREEN supportive prompt only
- no RED suggestions
- strong cooldowns and no repeated nagging

Policy still enforces RED hard blocks during panic state.

---

# 17. Failure Modes and Safe Defaults

If any proactive component fails:

## 17.1 Watcher failure
- skip trigger
- log error
- do not fabricate trigger

## 17.2 Scoring failure
- suppress intervention
- log error

## 17.3 LLM drafting failure
- either use deterministic fallback text template or skip
- do not block the whole Core system

## 17.4 Policy/Approval failure
- no execution
- log failure

Default behavior should be:
- fewer interventions
- safer interventions
- no silent side effects

---

# 18. Test Requirements (Quality Gate)

The Proactive Engine should not be integrated without tests for:

1. inactivity trigger windows
2. quiet hours suppression
3. cooldown enforcement
4. escalation caps
5. panic-state proactive restrictions
6. deterministic scoring outputs
7. no bypass of PolicyEngine/ApprovalManager
8. audit logging of interventions

---

# 19. Design Outcome

The Proactive Engine is not "autonomous spam."

It is a **governed behavioral support layer** that:

- notices patterns
- proposes timely nudges
- respects boundaries
- enforces safety
- stays auditable

Combined with Core governance, this enables Genesis to be proactive **without becoming unsafe or manipulative**.

---
