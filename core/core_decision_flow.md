Perfect. Below is the second document:

⸻

CORE_DECISION_FLOW.md

# CORE_DECISION_FLOW.md
_Last updated: 2026-02-23_

## 0. Purpose

This document defines the **exact deterministic decision pipeline** inside Genesis Core.

It describes:

- How actions move from proposal → execution
- How GREEN / YELLOW / RED are evaluated
- How panic state overrides work
- How approvals are issued and verified
- How behavior monitoring ties into decisions

This file is intentionally precise so that:
- Codex can review for correctness
- Implementation can be audited
- No hidden execution paths exist

---

# 1. End-to-End Flow Overview

User Input (Telegram / CLI / Future UI)
↓
Coordinator (LLM routing)
↓
Specialist (LLM proposes draft or ActionProposal)
↓
CORE PIPELINE
1) ActionRegistry.validate()
2) PolicyEngine.evaluate()
3) ApprovalManager (if required)
4) Execute (if allowed)
↓
EventLedger.log()

**Important:**
LLMs never execute side effects directly.
All real-world effects must pass through Core.

---

# 2. Action Proposal Structure

Specialists may return:

- Plain text response (safe)
OR
- ActionProposal:

```python
{
    "action_name": str,
    "payload": dict,
    "correlation_id": str
}

Only ActionProposal enters the Core pipeline.

⸻

3. Step 1 — Action Registry

3.1 Responsibilities
	•	Ensure action exists (closed-world model)
	•	Validate payload schema
	•	Determine risk tier

3.2 Risk Tiers

Risk	Meaning
GREEN	No side effects. Safe suggestions.
YELLOW	Read-only or preparatory. Needs approval gate.
RED	External side effects. Must require explicit confirmation.

3.3 Example

draft_message → GREEN
ledger_query → YELLOW
send_message → RED

If unknown action:
→ raise same UnknownAction/Validation error
→ no further evaluation

⸻

4. Step 2 — Policy Engine

4.1 Inputs

evaluate(action_name, payload, context)

Where context may include:

{
    "explicit_user_confirmation": bool,
    "panic_state": bool,
    ...
}


⸻

4.2 Normal Mode Rules

Risk	allowed	requires_approval
GREEN	True	False
YELLOW	True	True
RED	True only if explicit_user_confirmation=True	

If RED and no confirmation:
	•	allowed = False
	•	requires_approval = True

⸻

4.3 Panic State Override

If:

context["panic_state"] == True

Rules become:

Risk	allowed	requires_approval
GREEN	True	False
YELLOW	True	True
RED	False	False (hard block)

Even if explicit confirmation is present:
RED must be blocked.

Reason example:

"Blocked due to panic_state override"


⸻

5. Step 3 — Approval Manager

If PolicyDecision.requires_approval == True:
	1.	Create ApprovalRequest:
	•	approval_id (UUID)
	•	payload_hash (sha256 canonical JSON)
	•	expires_at (TTL default 300s)
	•	status = PENDING
	2.	Return message to user:

This action requires approval.
Reply with /approve <approval_id> to continue.


⸻

5.1 Approval Verification

On grant:

verify(approval_id, action_name, payload)

Must check:
	•	status == GRANTED
	•	not expired
	•	payload_hash matches
	•	action_name matches

If mismatch:
→ reject execution

⸻

6. Step 4 — Execution

Execution only occurs if:

PolicyDecision.allowed == True
AND (requires_approval == False OR verified approval)

Executor must:
	•	Perform side effect
	•	Return structured result
	•	Log execution event

⸻

7. Step 5 — Event Ledger Logging

Every stage logs:

Event Type
action_proposed
action_validated
policy_decision
approval_requested
approval_granted
approval_denied
execution_started
execution_completed
execution_failed

All include:
	•	timestamp
	•	correlation_id
	•	action_name
	•	payload hash (never raw secrets)

⸻

8. Behavior Monitoring Integration

The Behavior Engine reads EventLedger and derives signals:

Examples:
	•	multiple RED attempts in short window
	•	repeated panic_state toggles
	•	late-night impulsive purchase attempts
	•	inactivity for N days
	•	abandoned projects

It may propose:

draft_message
draft_plan
summarize_events

These are GREEN actions.

If Behavior Engine proposes RED:
→ it still goes through PolicyEngine
→ no bypass allowed

⸻

9. Example Scenarios

⸻

Scenario A: Draft Social Post

User: “Write a LinkedIn post about AI kiosks”

Action:

draft_message

Risk: GREEN
Decision:

allowed=True
requires_approval=False

Result: immediate text response

⸻

Scenario B: Create Calendar Event

Action:

create_calendar_event

Risk: RED

If no confirmation:

allowed=False
requires_approval=True

User must approve.

⸻

Scenario C: Panic State Purchase Attempt

User in panic_state=True
Action:

web_submit_purchase

Risk: RED

Decision:

allowed=False
requires_approval=False
reason="Blocked due to panic_state override"

Hard stop.

⸻

Scenario D: Yellow in Panic

Action:

ledger_query

Risk: YELLOW

Decision:

allowed=True
requires_approval=True

Still allowed but gated.

⸻

10. Guarantees

Genesis Core guarantees:
	1.	No unknown actions can execute
	2.	No RED action executes silently
	3.	Panic state prevents high-risk execution
	4.	All decisions are deterministic
	5.	All steps are logged
	6.	Approval tokens bind to payload hash
	7.	Behavior engine cannot bypass policy

⸻

11. What This Enables

With this pipeline:

Genesis becomes:
	•	Proactive but safe
	•	Helpful but controlled
	•	Capable but auditable
	•	Intelligent but governed

Core is the difference between:
“LLM with tools”
and
“A Personal Operating System with judgment.”

⸻


