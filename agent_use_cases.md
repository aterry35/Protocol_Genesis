# Genisis Agent Use Cases

This document provides practical, example-driven use cases for each Genisis agent:

- `Nexus` (Coordinator)
- `Shadow` (Memory and Context)
- `Alfred` (Concierge)
- `Cyber` (Sysadmin)

## 1) Nexus (Coordinator)

Nexus is the entry point. It analyzes user intent and routes work to the correct specialist.

### Example A: File request routing

- User message: `Find my resume PDF and send it here.`
- Nexus action:
  - Detects file intent.
  - Delegates to `sysadmin`.
- Expected internal command:
```json
{"delegate_to":"sysadmin","args":"Find my resume PDF and send it here."}
```
- User-facing outcome:
  - User gets file search results and a confirmation prompt before any file is sent.

### Example B: Real-world recommendation routing

- User message: `I want dinner nearby, nothing heavy.`
- Nexus action:
  - Detects real-world request.
  - Delegates to `concierge`.
  - May use `shadow` context first if preference clarification is needed.
- Expected user-facing outcome:
  - Personalized suggestions that account for remembered preferences.

### Example C: Emotional/supportive message routing

- User message: `I feel overwhelmed today.`
- Nexus action:
  - Detects memory/context/mental-state signal.
  - Delegates to `shadow` for context-sensitive guidance.
- Expected user-facing outcome:
  - Calm, supportive response tailored to known user patterns.

## 2) Shadow (Memory and Context)

Shadow observes history and updates long-term memory (`memory/user_psychology.json`) with structured facts.

### Example A: Preference extraction

- Input signals:
  - User: `Pasta feels too heavy for me at night.`
  - User: `I usually prefer salads or sushi.`
- Shadow memory update:
  - Add preference: `Pasta feels heavy at night`
  - Add preference: `Prefers salads and sushi`
- System impact:
  - Future recommendations avoid heavy pasta by default.

### Example B: Pattern detection

- Input signals:
  - Repeated messages on Monday mornings indicating stress.
- Shadow memory update:
  - Add fact: `User tends to be stressed Monday mornings`
- System impact:
  - Proactive check-ins and concise prep suggestions on Mondays.

### Example C: Urgent context signal

- Input signals:
  - Upcoming calendar event + unread critical email.
- Shadow action:
  - Adds urgent action note for Nexus.
- System impact:
  - Nexus can proactively send a briefing reminder.

## 3) Alfred (Concierge)

Alfred handles real-world planning and recommendations with user constraints.

### Example A: Food recommendations

- User request (via Nexus): `Find top-rated sushi places near me with light options.`
- Alfred action:
  - Applies memory preferences from Shadow.
  - Returns ranked options with short rationale.
- Expected output style:
  - `Option`, `Distance`, `Price range`, `Why it matches`.

### Example B: Travel planning

- User request (via Nexus): `Plan a weekend trip, minimal driving.`
- Alfred action:
  - Uses known constraints (e.g., drive tolerance, budget).
  - Produces 2-3 practical itineraries.
- Expected output style:
  - `Destination`, `Travel time`, `Estimated cost`, `Highlights`.

### Example C: Purchase workflow

- User request (via Nexus): `Find a good standing desk under $500.`
- Alfred action:
  - Produces a structured purchase summary.
  - Defers final purchase until explicit confirmation flow.
- Expected output style:
  - `Item`, `Price`, `Vendor`, `Pros/Cons`.

## 4) Cyber (Sysadmin)

Cyber handles local file and system operations with safety boundaries.

### Example A: File discovery and safe send

- User request (via Nexus): `Find project_plan.docx and send it.`
- Cyber action:
  - Returns structured command for file search.
  - System searches allowed directories only.
  - User must explicitly `CONFIRM` before sending.
- Expected internal command:
```json
{"action":"find_file","filename":"project_plan.docx"}
```

### Example B: Directory organization (non-destructive)

- User request (via Nexus): `Help organize my Downloads folder by file type.`
- Cyber action:
  - Proposes plan first.
  - Requests explicit confirmation before changes.
- Safety behavior:
  - No destructive action without user consent.

### Example C: Basic diagnostic support

- User request (via Nexus): `System feels slow, where should I start?`
- Cyber action:
  - Suggests safe diagnostics (disk usage, startup load, large files).
  - Returns actionable next steps.

## End-to-end Example Flow

User: `I am hungry, nothing heavy.`

1. Nexus classifies intent and routes appropriately.
2. Shadow context indicates preferred lighter food patterns.
3. Alfred generates nearby options aligned with those preferences.
4. Nexus returns a concise final response to the user.

This is the intended Coordinator-Specialist pattern: route, enrich with memory, execute by specialist, return final answer.
