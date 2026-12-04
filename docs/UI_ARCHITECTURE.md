# CHA-BAGAN OPS AI — screen architecture

One sidebar, seven pages, one guided incident flow. Every page answers one question.

## Navigation

| Page | URL | Question it answers | Main data source |
|---|---|---|---|
| Overview | `/ui/command/<panel>` | Is anything burning right now? | `/services`, `/incidents`, `/alerts`, `/mesh/live/state` |
| Incidents | `/ui/incidents` | What is open, how bad, what kind? | `/incidents` |
| Incident | `/ui/incidents/<id>/<tab>` | What do I do next for this one? | `/incidents/<id>` and its sub-routes |
| Services | `/ui/services/<name>` | How is each service doing over time? | `/mesh/live/state`, `/services/<name>/series` (Prometheus) |
| Changes | `/ui/changes` | What changed, who changed it, what was applied? | `/changes` (controller history, GitHub PRs) |
| Logs | `/ui/logs` | What did the services say? | `/logs` (Loki) |
| Audit log | `/ui/audit` | Who did what, and what was refused? | `/audit-log` |
| Settings | `/ui/settings` | Which adapters and autonomy are active? | `/config/adapters`, `/agent/*` |

The top bar keeps global status (API, SSE, adapters, pipeline, autonomy, kill switch) on every page.

## Incident categories

- **Level:** SEV-1, SEV-2, SEV-3 (from user-visible blast radius).
- **Type** (from the attribution mechanism): Config change, Capacity / overflow, Canary, Rate limit, Upstream app,
  Pod crash, Latency, Needs review.
- **Source:** Live mesh (opened by the watcher or *Detect from live mesh*) or Scenario (recorded fixture A–R).
- **Status:** open states, or closed as RESOLVED (verified) / DISMISSED (no remediation; history kept).

## The incident flow: 5 steps

The header shows **Step N of 5** and one primary action (the Next Decision card). Steps are clickable.

| Step | Done when | Tab |
|---|---|---|
| 1 Detect | Always (the incident exists because the SLO burned) | 1 · Detect |
| 2 Diagnose | Attribution names object, field, old → new value and change | 2 · Diagnose |
| 3 Approve | A named human approved the plan; safety gates evaluated | 3–5 · Approve, fix, close |
| 4 Fix | Action executed (for GitOps: PR opened, merged with the approval code, controller synced) | 3–5 |
| 5 Verify & close | Measured cause removed and symptom resolved, then closed by a human | 3–5 |

NEEDS_REVIEW and ESCALATED show as a warning on the current step instead of a separate track.
Records live in two secondary tabs: **Agent log** (trajectory and guardrails) and **History** (audit and alerts).

## Design rules

- Dense dashboard spacing, dark theme, semantic status colors: green healthy, amber attention, red failing.
  Status is never shown by color alone; every chip has text.
- One primary action per screen; destructive and irreversible actions are human-only and confirmed.
- Tables scroll inside their own container; the page never scrolls sideways.
- Keyboard: every control is a real button or link with a visible focus ring; Ctrl+K opens the scenario runner.
