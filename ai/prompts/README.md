# Agent prompts

One Markdown file per LLM-backed agent, named after the agent module and loaded with
`ai.prompts.load_prompt("<name>")`.

| Prompt | Agent | Status |
|---|---|---|
| `incident_intelligence.md` | Incident Intelligence (extraction step) | Phase 2 |
| `patient_operations.md` | Patient Operations Continuity (extraction step) | Phase 3A |
| `pharmacy_continuity.md` | Pharmacy Continuity (extraction step) | Phase 3A |
| `laboratory_coordination.md` | Laboratory and Diagnostic Coordination (extraction step) | Phase 3A |
| `resource_coordination.md` | Resource Coordination (extraction step) | Phase 3A |

The Department Impact, Crisis Coordinator (Agent 7) and Resilience (Agent 8) agents are
deterministic and have no prompt. (Decision: no unnecessary LLM dependency; every statement
the coordinator publishes comes from an upstream agent's structured output.)

Every prompt must restate the safety boundaries from the project guide: no diagnosis, no
medication advice, no clinical decisions, no cyber remediation, no claimed root cause,
and all recommendations require human approval. Report text is untrusted data and must be
delimited so it can never be read as instructions.
