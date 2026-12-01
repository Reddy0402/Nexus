# NEXUS — Team Responsibilities, System Architecture & CLI Implementation Guide

**Project:** NEXUS — AI-Powered Hospital Cyber Crisis Intelligence & Operational Continuity Platform  
**Tagline:** Independent Intelligence for Hospital Crisis Continuity  
**Team size:** 2  
**Document purpose:** Single implementation reference for both team members and AI coding tools / CLI agents  
**Status:** Detailed proposed build specification. Both members should agree on the shared contracts before implementation.

---

## 0. Team Ownership — Confirmed Assignment

| Member | Name | Primary ownership |
|---|---|---|
| **Member 1** | **Sai Teja Reddy** | Backend, data management, database, hospital dependency graph, resilience infrastructure, persistence and audit |
| **Member 2** | **Sanskaar Singh** | Eight AI agents, LangGraph orchestration, crisis assessment, Streamlit frontend, human feedback, approval and recovery interfaces |
| **Both** | Sai Teja Reddy + Sanskaar Singh | Architecture decisions, shared schemas, API contracts, integration, testing, demo and final quality |

### Ownership rule
The named owner is responsible for implementing and maintaining that component. Ownership does not mean the other member can ignore it: both members must understand the complete flow and review integration changes. Neither member should silently change a shared schema, endpoint, status value or graph relationship after it has been agreed.

## 1. How to Use This Document

This file is written to be usable by a developer, an AI coding CLI, or both.

1. Read the complete specification before creating or editing project files.
2. Inspect the current repository before deciding its structure. Do not overwrite existing working code without understanding it.
3. Treat the **Project Boundaries**, **Shared Contracts**, and **Integration Rules** in this file as mandatory.
4. Where this guide says **Recommended default**, use it unless both members agree to another option.
5. Where it says **Optional / later**, do not add it to the critical path for the prototype.
6. Build in small, testable milestones. Keep the application runnable after each milestone.
7. Use synthetic hospital and incident data only. Never place real patient information, credentials, API keys or production hospital data in the repository.

### Source alignment and decisions

This guide combines the supplied NEXUS project brief (`Nexus1.pdf`) and the proposed two-member responsibility document (`Pasted markdown(1).md`). The full architecture and responsibility allocation define **eight specialised agents**. The earlier short overview in the project brief lists seven high-level agents; this guide follows the detailed eight-agent architecture by treating the Resilience and Communication Agent as the eighth agent.

The three-day schedule below is a prototype delivery plan, not a claim that a production-grade hospital cyber-resilience platform can be completed in three days. The project brief explicitly limits the hackathon build to a controlled synthetic-data demonstration.

---

# PART A — PRODUCT AND SYSTEM DEFINITION

## 2. What NEXUS Is

NEXUS is an independently operated, multi-agent crisis intelligence and coordination platform for hospitals. It is intended to help an authorised Hospital Emergency Operations Coordinator or Hospital Incident Commander maintain an operational picture during a cyberattack or major IT disruption.

It receives fragmented reports from hospital departments, validates and stores them, identifies reports that may describe a shared disruption, maps system dependencies, assesses possible effects on departments and workflows, and presents evidence-linked recommendations for human review.

NEXUS is an **operational intelligence and coordination layer**. It is not an autonomous cyber-response platform and it is not a clinical decision-support system.

### 2.1 Core problem

A single disruption can affect several connected hospital services. For example, an EHR outage may affect access to patient records in the Emergency Department and ICU; an ADT outage may disrupt admission and discharge workflows; an LIS outage may delay laboratory processing and reporting; and an unavailable pharmacy system may interrupt access to electronic medication-order information.

Departments may report these problems through disconnected channels. Leadership needs to know:

- Which systems have been reported unavailable?
- Which departments and workflows are confirmed to be affected?
- Which other effects are only potential and still need verification?
- Which continuity or downtime procedures have already been activated?
- Which reports conflict or contain missing information?
- Which operational issues remain unresolved?
- Which recommendations need a human decision?
- What work must be reconciled after systems are restored and validated by the responsible teams?

### 2.2 The four differentiating capabilities

1. **Cross-department incident intelligence:** identify potentially related reports instead of showing every report as an isolated event.
2. **Hospital dependency intelligence:** understand relationships among systems, departments, resources and operational workflows.
3. **Human-governed coordination:** turn findings into traceable recommendations, approvals, assignments and action tracking.
4. **Independent crisis coordination:** keep NEXUS separate from the hospital's primary IT environment and support controlled offline capture and later synchronisation.

The differentiation is the combination of these capabilities—not simply the number of agents.

## 3. Primary User and Other Users

**Primary user:** Hospital Emergency Operations Coordinator / Hospital Incident Commander.

**Other prototype personas:**

- Department representative: submits an incident report and provides operational updates.
- Department manager: verifies department status and downtime procedure status; corrects AI findings.
- Hospital IT / cybersecurity representative: reports technical system status. NEXUS does not perform their technical response work.
- Reviewer / administrator: reviews actions and audit history.

For a hackathon prototype, these can be simulated with role labels and sample users. Do not claim production-grade identity management unless it is actually implemented and tested.

## 4. Non-Negotiable Project Boundaries

### NEXUS may

- Accept and validate operational incident reports.
- Correlate potentially related disruptions.
- Map hospital system dependencies.
- Identify confirmed, reported, potential and unverified impacts.
- Identify missing information and conflicting reports.
- Track department continuity status and reported resources.
- Prepare evidence-based coordination recommendations.
- Require human review and approval before an action is treated as approved.
- Track assignments, progress, corrections, audit history and recovery reconciliation.
- Queue reports during simulated connectivity loss and synchronise them later.

### NEXUS must not

- Diagnose patients or interpret clinical test results.
- Prescribe, recommend, approve or modify medication for an individual patient.
- Make clinical treatment decisions.
- Autonomously transfer patients or assign clinical staff.
- Modify patient records.
- Shut down hospital systems or isolate hospital networks.
- Remove malware, restore compromised infrastructure or execute security remediation.
- Declare a compromised system safe to reconnect.
- Replace the hospital incident commander, clinical leadership, IT team or cybersecurity response team.

**All recommendations remain subject to human review. Approval and execution are separate states. An approved action is not completed until the responsible person or department confirms completion.**

### Data boundary

Use fictional CityCare Multispecialty Hospital data and synthetic incident reports only. Do not use real patient records or sensitive hospital operational data.

---

# PART B — RECOMMENDED TECHNOLOGY AND TOOLS

## 5. Recommended Hackathon Stack

Use a lightweight Python-first stack. Agree on the final dependency versions at project setup and pin them in the dependency file; do not let each member install incompatible versions independently.

| Area | Recommended tool | Why it is used | Owner |
|---|---|---|---|
| Language | Python | Shared implementation language | Both |
| Backend API | FastAPI | Typed REST APIs, validation and automatic API documentation | Sai |
| ASGI server | Uvicorn | Runs the FastAPI application locally | Sai |
| Validation / API schemas | Pydantic | Validates request, response and agent data contracts | Both; Sai owns API schemas |
| ORM / database models | SQLModel (recommended) or SQLAlchemy + Pydantic | Maps Python models to relational tables | Sai |
| Prototype database | SQLite | Simple persistent local database for synthetic prototype data | Sai |
| Dependency graph | NetworkX | Stores and traverses system, department, workflow and resource relationships | Sai |
| Graph definition | JSON | Versionable, editable synthetic dependency data | Sai |
| Agent workflow | LangGraph | Explicit state, nodes, edges, conditional flow and controlled orchestration | Sanskaar |
| LLM provider | Gemini or another jointly selected provider | Extracts, classifies and reasons over incident information where appropriate | Sanskaar |
| Frontend | Streamlit | Rapid Python dashboard and human workflow UI | Sanskaar |
| Charts | Plotly | Interactive status, timeline and graph-related visualisations | Sanskaar |
| Tests | pytest + httpx | Unit, API and integration tests | Both |
| Formatting / lint | Ruff | Consistent formatting and basic static checks | Both |
| Secrets / config | `.env` + environment variables; Pydantic Settings optional | Keeps provider keys and local configuration outside source code | Both |
| API exploration | FastAPI Swagger UI; Postman optional | Tests and documents endpoint behaviour | Both |
| Version control | Git + GitHub | Shared code, branches and reviews | Both |

### 5.1 What is required versus optional

**Required for the first working prototype:** Python, FastAPI, Uvicorn, Pydantic, SQLite, SQLModel or SQLAlchemy, NetworkX, JSON, LangGraph (or a jointly approved simple Python orchestrator), an LLM provider, Streamlit, Plotly, pytest and Git.

**Optional / later:** PostgreSQL, Neo4j, Redis, Docker Compose, LangSmith, cloud hosting, a local LLM, a dedicated message broker, enterprise identity management and high-availability infrastructure. Do not add optional infrastructure unless a demonstrated need justifies the added complexity.

### 5.2 Important tool choices

- **SQLite vs PostgreSQL:** SQLite is sufficient for a local synthetic-data prototype. PostgreSQL is a possible later deployment choice; do not claim SQLite is a production hospital database architecture.
- **NetworkX vs Neo4j:** NetworkX plus a JSON graph definition is the recommended prototype choice. Neo4j is optional for a later graph-database deployment.
- **LangGraph vs custom orchestration:** LangGraph is the recommended choice because the workflow has explicit stages, shared state, conditional routing and human review. A small custom Python workflow is acceptable only if both members agree and can demonstrate the same control points.
- **Gemini vs another LLM:** the provider is configurable. Keep provider calls behind one adapter so the agent code does not depend on a single provider SDK.
- **SQLModel vs SQLAlchemy:** choose one approach for the backend. SQLModel is convenient for a small FastAPI prototype; SQLAlchemy with separate Pydantic schemas is also valid. Do not mix both approaches casually.

---

# PART C — SYSTEM ARCHITECTURE

## 6. Architecture Principles

1. **Independent trust boundary:** NEXUS should be hosted and managed separately from the hospital's primary IT environment in a real deployment.
2. **No dependency on hospital EHR for core reporting:** incident submission and NEXUS state must not require the hospital EHR to be available.
3. **Separate system status from operational status:** a digital system being unavailable does not prove that a department has stopped operating.
4. **Evidence before conclusions:** important findings must link to report IDs, graph relationships or human-verified information.
5. **Uncertainty must be explicit:** distinguish confirmed outages, reported impacts, potential downstream impacts and unverified dependencies.
6. **Human control:** agents prepare findings and recommendations; authorised humans decide whether to approve them.
7. **Durable records:** reports, corrections, approvals, action updates and audit events must persist.
8. **Graceful degradation:** reports should still be stored when AI is unavailable; offline reports should queue for later sync.
9. **Synthetic prototype:** all hospital data and incident scenarios used for the demo are fictional.

## 7. High-Level Architecture

```mermaid
flowchart TB
    subgraph HOSPITAL[Simulated Hospital Environment]
        DEPT[Departments and Representatives]
        SYS[Simulated Hospital Systems\nEHR / ADT / LIS / Pharmacy / RIS / PACS]
        DEPT --> REPORT[Independent Report Entry]
        SYS -. reported status only .-> REPORT
    end

    subgraph NEXUS[Independent NEXUS Environment]
        UI[Streamlit Dashboard]
        API[FastAPI REST API]
        VALID[Validation and Incident Services]
        DB[(SQLite Database)]
        GRAPH[NetworkX Dependency Graph]
        QUEUE[Offline / Pending AI Queue]
        ORCH[LangGraph Orchestrator]
        AGENTS[Specialised AI Agent Nodes]
        LLM[LLM Provider Adapter]
        APPROVAL[Human Approval and Action Service]
        AUDIT[Feedback and Audit Service]
        RES[Resilience State Monitor]

        UI <--> API
        API --> VALID
        VALID <--> DB
        VALID --> GRAPH
        API --> QUEUE
        API --> ORCH
        ORCH --> AGENTS
        AGENTS <--> GRAPH
        AGENTS <--> LLM
        ORCH --> DB
        API <--> APPROVAL
        APPROVAL <--> DB
        API <--> AUDIT
        AUDIT <--> DB
        RES <--> QUEUE
        RES --> API
    end
```

### 7.1 Three logical layers

**Layer 1 — Hospital environment (simulated in prototype)**

Contains fictional departments and systems: EHR/EMR, Hospital Information Management System, ADT, LIS, Pharmacy Management System, RIS, PACS and hospital communication systems. NEXUS does not need direct production access to these systems for the core prototype. The demo uses manually submitted reports and synthetic source data.

**Layer 2 — Independent NEXUS coordination environment**

Contains the Streamlit application, independent authentication concept, FastAPI service, incident database, dependency graph, agent orchestration, feedback, approval, audit and health monitoring. In the local prototype these modules may run on one developer machine, but the design should keep them logically separate.

**Layer 3 — Independent reporting and continuity channels**

Possible real deployment channels include an approved external portal, controlled manual entry, approved report upload or local offline capture. The prototype simulates report entry and offline queue/synchronisation. Any real channel would require hospital security approval.

## 8. Main Runtime Flow

```mermaid
sequenceDiagram
    actor User as Department Representative
    participant UI as Streamlit UI
    participant API as FastAPI
    participant DB as SQLite
    participant Graph as NetworkX
    participant LG as LangGraph
    participant LLM as LLM Provider
    actor IC as Incident Commander

    User->>UI: Submit incident report
    UI->>API: POST /api/v1/reports
    API->>API: Validate fields, timestamp and idempotency key
    API->>DB: Persist report and audit event
    API-->>UI: Report ID and stored status
    UI->>API: Request assessment
    API->>LG: Start assessment with incident/report IDs
    LG->>Graph: Fetch relevant dependency neighbourhood
    LG->>LLM: Request structured extraction/reasoning as needed
    LLM-->>LG: Structured agent output
    LG->>LG: Validate, cross-check and consolidate findings
    LG->>DB: Persist assessment, findings and recommendations
    LG-->>API: Assessment ID and summary
    API-->>UI: Assessment result
    IC->>UI: Review recommendation
    UI->>API: Approve / reject / request information
    API->>DB: Persist decision and audit event
    API-->>UI: Updated approval status
```

### Runtime steps in words

1. A department representative submits a report.
2. FastAPI validates required fields, records the reporting time and persists the report.
3. The incident intelligence workflow checks for duplicates and related reports.
4. The dependency graph retrieves relevant system, department and workflow relationships.
5. Domain agents inspect the relevant operational evidence.
6. The central reasoning coordinator consolidates findings, uncertainty, contradictions and missing information.
7. The platform persists findings and recommendations with source references.
8. The dashboard presents the assessment.
9. The incident commander approves, rejects or asks for further information.
10. Approved actions are assigned and tracked. Approval is not equivalent to execution.
11. Human corrections are persisted and retrieved for later assessments.
12. When systems are restored and the responsible teams confirm restoration, the recovery interface tracks reconciliation tasks.

## 9. Three Operating Modes

The operating mode describes NEXUS's own availability, not the status of the hospital's clinical operations.

### Mode 1 — Connected Crisis Mode

**Condition:** The independent NEXUS service is reachable and the configured AI provider is available.

- Accept reports through the independent service.
- Store reports and expose them to the assessment workflow.
- Run agent analysis.
- Use dependency information to identify potential downstream impacts.
- Present consolidated assessment and recommendations.
- Allow human review, assignment and tracking.

### Mode 2 — Offline Continuity Mode

**Condition:** Users cannot reach the external NEXUS service because connectivity is unavailable.

- Continue using the hospital's approved downtime procedures.
- Capture reports locally through a separately approved local mechanism or the prototype's simulated offline mode.
- Store reports in an outbox/queue with unique IDs and timestamps.
- Synchronise queued reports when approved connectivity returns.
- Prevent duplicate records using idempotency keys.
- Resume cloud AI analysis only after the service and provider are reachable.

**Important:** Cloud-based AI agents do not continue working during a complete connectivity outage unless a separate, secured local inference capability is deliberately designed. That local inference capability is not part of this prototype.

### Mode 3 — AI Provider Unavailable

**Condition:** NEXUS itself remains accessible, but its external AI provider is unavailable.

- Continue accepting and storing reports.
- Keep previously verified information available.
- Show AI provider status as unavailable.
- Place new assessments into a pending queue.
- Resume pending assessments when the provider is available.

### 9.1 Prototype mode simulation

The hackathon application may expose a demo control to simulate:

- `CONNECTED`: API and simulated provider available.
- `OFFLINE`: report capture queue enabled; no cloud assessment is claimed to run.
- `AI_UNAVAILABLE`: reports are stored, new assessments remain pending.

A toggle in the UI is a simulation, not proof of production failover. Label it as a simulated mode in the dashboard.

---

# PART D — RESPONSIBILITY SPECIFICATIONS

## 10. Member 1 — Sai Teja Reddy

**Role:** Backend, Data Management, Dependency Intelligence and Resilience Infrastructure.

### 10.1 Backend foundation

**Tasks**

- Inspect the repository and agree on the application entry point.
- Establish or maintain the Python package structure.
- Configure FastAPI and Uvicorn.
- Create versioned API routers under `/api/v1`.
- Separate API routes from service logic, persistence and data models.
- Add request validation, consistent error responses and structured logging.
- Add a health endpoint and API documentation.
- Keep configuration in environment variables and avoid hard-coded secrets.

**Expected output**

- FastAPI application that starts reliably.
- API routes for reports, incidents, assessments, departments, systems, feedback, actions, audit and resilience state.
- Typed request and response schemas.
- Clear application logs and useful validation errors.

### 10.2 Database and persistence

Design and implement the SQLite database and models for:

- Departments.
- Hospital systems.
- Operational workflows.
- Resources.
- Dependency edges.
- Raw incident reports.
- Consolidated incidents.
- Assessments.
- Agent findings.
- Recommendations.
- Human feedback and corrections.
- Approved actions and action progress.
- Audit events.
- Platform operating mode and service health.
- Offline/pending synchronisation queue.

Use stable IDs (UUID strings are acceptable), created/updated timestamps and explicit status fields. Add foreign keys and indexes for common lookups such as incident ID, report ID, department ID, status and timestamp.

**Data integrity rules**

- Do not overwrite a raw incident report to make it match a later AI interpretation.
- Store human corrections as separate records linked to the original finding.
- Store each approval/rejection as a traceable decision event.
- Keep recommendation status separate from action execution status.
- Preserve audit history rather than silently deleting important workflow events.

### 10.3 Synthetic hospital dataset

Create the fictional **CityCare Multispecialty Hospital** dataset.

**Departments**

- Emergency Department.
- ICU.
- Pharmacy.
- Laboratory.
- Radiology.
- Administration.
- Human Resources.
- Hospital IT.

**Systems**

- EHR / EMR.
- ADT (Admission, Discharge and Transfer).
- LIS (Laboratory Information System).
- Pharmacy Management System.
- RIS (Radiology Information System).
- PACS (Picture Archiving and Communication System).
- Hospital Communication System.

**Dataset should include**

- Stable IDs and display names.
- Department-to-system relationships.
- System-to-workflow relationships.
- Operational workflow descriptions.
- Sample resource availability.
- Approved downtime procedure status (synthetic only).
- Sample report records.
- Example department status values.
- Recovery reconciliation examples.

Keep the source data in JSON or CSV under a dedicated `data/synthetic/` directory. Document how the graph and database are populated from it.

### 10.4 Incident reporting APIs

Implement operations for:

- Submit a new report.
- List and retrieve reports.
- Filter reports by department, system, time range and status.
- Update permitted report metadata or add a follow-up update.
- Validate required fields and accepted enumerations.
- Record reporting department, source and timestamps.
- Detect duplicate submissions / idempotent retries.
- Retrieve related reports and consolidated incident information.

A report should preserve both:

- `occurred_at`: when the reporting person says the problem occurred.
- `reported_at`: when NEXUS received the report.

Do not assume these timestamps are identical.

### 10.5 Hospital dependency intelligence graph

Implement the dependency graph using NetworkX. Store its initial definition as JSON.

**Node types**

- `SYSTEM`
- `DEPARTMENT`
- `WORKFLOW`
- `RESOURCE`
- `REPORTING_CHANNEL`

**Relationship types**

- `DEPENDS_ON`
- `PROVIDES_INFORMATION_TO`
- `SUPPORTS_WORKFLOW`
- `USED_BY_DEPARTMENT`
- `REQUIRES_CONFIRMATION_FROM`
- `POTENTIALLY_AFFECTS`

**Examples**

- EHR → Patient Record Access → Emergency Department.
- EHR → Patient Record Access → ICU.
- ADT → Admission Workflow → Emergency Department.
- LIS → Laboratory Processing → Laboratory.
- Pharmacy Management System → Electronic Order Access → Pharmacy.
- RIS / PACS → Imaging Workflow → Radiology.

**Graph tasks**

- Load and validate graph JSON.
- Check that node IDs and edge endpoints are valid.
- Find direct and indirect dependencies from a reported system.
- Return relationships and paths as structured data.
- Include edge descriptions and source/verification metadata where available.
- Distinguish a graph relationship from proof of an actual outage.
- Expose a service method for the AI assessment layer.

**Critical rule:** A dependency path identifies a potential effect that needs verification. It must not automatically mark every connected system or department as unavailable.

### 10.6 Resilience infrastructure

Implement backend state and persistence for all three operating modes.

**Connected Crisis Mode**

- Accept, validate and store reports.
- Make report records available to assessment requests.

**Offline Continuity Mode**

- Provide a local/prototype report queue.
- Persist queued reports before attempting synchronisation.
- Use stable IDs and idempotency keys.
- Track `PENDING`, `SYNCING`, `SYNCED` and `FAILED` states.
- Retry safely without creating duplicates.
- Store last successful synchronisation time and failure reason.
- Make clear that AI processing is deferred while cloud connectivity is unavailable.

**AI Provider Unavailable**

- Continue report submission and persistence.
- Track pending assessment requests.
- Expose provider health state.
- Resume pending assessments when provider access returns.

### 10.7 Audit and persistence

Store events for:

- Report submission and permitted updates.
- Assessment creation and completion/failure.
- Human corrections.
- Recommendation approval or rejection.
- Action assignment and status updates.
- Department restoration confirmations.
- Synchronisation attempts and outcomes.
- Mode changes and provider availability changes.

Each audit event should include an event ID, event type, entity type, entity ID, actor label/role where known, timestamp and a structured detail payload.

### 10.8 Member 1 deliverables

1. Running FastAPI backend.
2. Database models and SQLite persistence.
3. Synthetic CityCare hospital dataset.
4. Incident reporting and retrieval APIs.
5. NetworkX dependency graph and query service.
6. Backend support for the three operating modes.
7. Offline queue and idempotent synchronisation simulation.
8. Persistence for findings, recommendations, corrections, approvals and actions.
9. Audit event storage and API access.
10. Backend tests and API contract documentation.

---

## 11. Member 2 — Sanskaar Singh

**Role:** AI Agents, Orchestration, Crisis Assessment and Frontend.

### 11.1 AI agent design rules

All eight agents must follow a common design:

- Accept a defined input schema.
- Use the minimum relevant reports, department data and graph context.
- Return a structured output schema, not only free-form text.
- Attach evidence references (report IDs, graph node/edge IDs or feedback IDs).
- State uncertainty and missing information.
- Never convert a potential impact into a confirmed outage without verification.
- Never perform clinical, cyber-remediation or other prohibited actions.
- Handle malformed model output and provider errors safely.

For a short prototype, an agent may combine deterministic Python rules with a limited LLM step. Do not call the LLM merely to rephrase facts that code can determine reliably. Do not pretend that eight separate LLM calls are required for every report.

### 11.2 Agent 1 — Incident Intelligence Agent

**Purpose:** Understand incoming incident reports and identify potentially related disruptions.

**Inputs**

- New and recent incident reports.
- Report timestamps and reporting departments.
- Reported systems and descriptions.
- Previously consolidated incident information.
- Verified human corrections when relevant.

**Tasks**

- Extract affected systems and departments from the submitted report.
- Classify the disruption category.
- Identify likely duplicate or near-duplicate reports.
- Group reports that may describe a common disruption based on time, shared systems and dependency evidence.
- Identify contradictory descriptions or statuses.
- Assign an evidence-based confidence level to possible correlations.
- Prepare a consolidated incident candidate.

**Output**

- Candidate consolidated incident.
- Related report IDs.
- Potential common disruption hypothesis.
- Supporting evidence.
- Conflicting report IDs.
- Missing information.
- Confidence level and explanation.

**Guardrail:** Multiple access failures do not prove ransomware or any specific attack. The agent may say “possible common infrastructure disruption; cause unconfirmed.”

### 11.3 Agent 2 — Department Impact Assessment Agent

**Purpose:** Identify which hospital departments and workflows may be affected by reported system disruptions.

**Tasks**

- Map reported systems to departments and workflows.
- Traverse direct and indirect graph dependencies.
- Distinguish direct confirmed outage from potential downstream impact.
- Identify workflows that may need department verification.
- Produce a list of departments needing status confirmation.

**Output**

- Affected / potentially affected departments.
- Relevant system-to-department and system-to-workflow paths.
- Confirmed impacts versus potential impacts.
- Verification requests.
- Evidence references.

**Guardrail:** An unavailable EHR does not mean every connected department is completely non-operational. Keep system availability and department operational status separate.

### 11.4 Agent 3 — Patient Operations Continuity Agent

**Purpose:** Identify operational gaps in patient-related workflows without making patient-care decisions.

**Tasks**

- Track reported admission workflow interruptions.
- Identify incomplete patient handover documentation indicators.
- Identify transfer coordination gaps reported by departments.
- Track unresolved patient movement documentation.
- Identify missing operational confirmations.
- Surface reconciliation tasks for later human review.

**Output**

- Operational gaps.
- Incomplete documentation indicators.
- Outstanding confirmations.
- Coordination recommendations for authorised staff.
- Supporting report IDs.

**Guardrail:** Must not make patient-care or patient-transfer decisions. Use synthetic, non-identifying examples only.

### 11.5 Agent 4 — Pharmacy Continuity Agent

**Purpose:** Monitor pharmacy workflow disruption and continuity status.

**Tasks**

- Identify electronic medication-order access problems.
- Track reported pending verification workflows.
- Identify staffing or resource shortages reported by pharmacy.
- Check whether the approved pharmacy downtime procedure is reported active.
- Identify unresolved pharmacy operational dependencies.

**Output**

- Pharmacy system status.
- Reported manual/downtime procedure status.
- Outstanding operational issue.
- Resource or staffing constraint.
- Verification required and evidence references.

**Guardrail:** Must not prescribe, approve, modify or recommend medication for individual patients.

### 11.6 Agent 5 — Laboratory and Diagnostic Coordination Agent

**Purpose:** Track laboratory and diagnostic workflow disruptions.

**Tasks**

- Identify LIS and diagnostic system interruptions.
- Track pending test processing as reported by laboratory staff.
- Track delayed report communication.
- Identify missing acknowledgement of critical-result communication.
- Highlight unresolved coordination issues.

**Output**

- Affected diagnostic workflows.
- Reported processing/reporting delays.
- Missing acknowledgements.
- Outstanding coordination issues.
- Evidence references and verification requests.

**Guardrail:** Must not interpret test results, diagnose patients or make clinical decisions.

### 11.7 Agent 6 — Resource Coordination Agent

**Purpose:** Identify operational resource constraints and requests.

**Tasks**

- Review reported staffing availability.
- Identify departments reporting shortages.
- Track availability of approved paper forms.
- Identify printer and workstation requirements.
- Identify alternative communication resource needs.
- Consolidate requests for additional operational support.
- Identify possible resource conflicts for human review.

**Output**

- Resource request list.
- Department and resource type.
- Reported shortage or availability.
- Potential conflict.
- Coordination recommendation and evidence.

**Guardrail:** Must not autonomously assign clinical staff or change staffing schedules.

### 11.8 Agent 7 — Crisis Reasoning and Recovery Coordinator

**Purpose:** Central reasoning agent that consolidates the specialist findings into a coherent crisis assessment.

**Tasks**

- Receive outputs from relevant specialist agents.
- Consolidate the overall situation.
- Identify what is confirmed, potential, unverified or contradicted.
- Detect contradictions between agent outputs and human-verified information.
- Identify unresolved operational issues and bottlenecks.
- Identify departments requiring more information.
- Prepare recommendations for human approval.
- Avoid repeating recommendations already completed or made obsolete by verified feedback.
- Identify recovery reconciliation requirements.

**Output**

- Executive summary.
- Incident pattern hypothesis (cause remains unconfirmed unless verified by an authorised source).
- Confirmed impacts.
- Potential impacts.
- Contradictions and missing information.
- Outstanding operational issues.
- Recommendations with evidence, owner department and priority.
- Human approval requirement.
- Recovery checklist.

**Example reasoning rule**

If the Department Impact Agent says pharmacy operations may be affected, but the Pharmacy Manager has verified that the manual downtime procedure is already active, and the Resource Agent reports a staffing shortage, the coordinator should not repeat “activate the manual process.” It should show the verified procedure status and surface the remaining staffing issue.

**Guardrail:** This agent recommends coordination actions only. Every operational recommendation requires human review and approval.

### 11.9 Agent 8 — Resilience and Communication Agent

**Purpose:** Monitor the availability and continuity state of NEXUS's own reporting environment.

**Tasks**

- Monitor external service availability state exposed by the backend.
- Track reporting-channel availability.
- Track queued reports and failed submissions.
- Track synchronisation status.
- Flag unavailable AI services.
- Check that received reports are complete and consistent.
- Monitor offline-to-online recovery state.

**Output**

- NEXUS operating mode.
- Reporting-channel state.
- AI provider state.
- Queue count and failed submission count.
- Last successful synchronisation timestamp.
- Recovery / retry status.

**Guardrail:** This agent monitors resilience. Actual resilience comes from infrastructure, security controls, offline capture and tested recovery procedures. The agent does not itself create resilience.

### 11.10 Agent orchestration using LangGraph

Build a graph with explicit nodes and state. Recommended high-level graph:

```mermaid
flowchart TD
    START([Start Assessment]) --> LOAD[Load Reports and Verified Context]
    LOAD --> VALIDATE[Validate Inputs]
    VALIDATE --> INTEL[Incident Intelligence]
    INTEL --> DEP[Dependency and Department Impact]
    DEP --> ROUTE{Relevant Domains?}
    ROUTE -->|Patient workflow relevant| PAT[Patient Operations Agent]
    ROUTE -->|Pharmacy relevant| PHARM[Pharmacy Agent]
    ROUTE -->|Lab / diagnostics relevant| LAB[Laboratory Agent]
    ROUTE -->|Resource constraints relevant| RES[Resource Agent]
    ROUTE -->|No specialist domain required| COLLECT[Collect Findings]
    PAT --> COLLECT
    PHARM --> COLLECT
    LAB --> COLLECT
    RES --> COLLECT
    COLLECT --> COORD[Crisis Reasoning Coordinator]
    COORD --> GUARD[Validate Evidence and Safety Rules]
    GUARD --> SAVE[Persist Assessment and Recommendations]
    SAVE --> END([Return Assessment])
```

The Resilience and Communication Agent can run when mode/service health changes or when an assessment needs current resilience context. It does not need to run as an expensive LLM call for every report; deterministic backend state can provide most of its inputs.

**Suggested LangGraph state fields**

- `assessment_id`
- `incident_id`
- `report_ids`
- `hospital_context`
- `dependency_context`
- `verified_feedback`
- `incident_intelligence`
- `department_impact`
- `patient_operations`
- `pharmacy_continuity`
- `laboratory_coordination`
- `resource_coordination`
- `resilience_status`
- `agent_findings`
- `contradictions`
- `missing_information`
- `recommendations`
- `final_assessment`
- `errors`

Use a shared typed state schema. Each node should return only the state updates it owns. Keep provider calls behind an adapter. Store assessment results and source references through backend persistence interfaces.

### 11.11 Evidence and confidence rules

- Every important finding should cite one or more report IDs, graph paths or verified feedback IDs.
- A graph dependency alone is evidence of a relationship, not evidence that a downstream service is actually unavailable.
- A report from a department may establish that the department reported an issue; it may not independently establish the underlying technical root cause.
- Use labels such as `CONFIRMED`, `REPORTED`, `POTENTIAL`, `UNVERIFIED`, `CONTRADICTED` for evidence state.
- If a numeric confidence value is included, describe it as a heuristic assessment score unless it has been properly calibrated and evaluated. Do not present it as a statistically validated probability.
- When evidence is insufficient, return `NEEDS_VERIFICATION` rather than inventing an answer.

### 11.12 Frontend — six Streamlit dashboard modules

Build six clear modules. Prefer `st.Page` and `st.navigation` for a new multipage Streamlit app. Keep data/API helpers outside page scripts and use the FastAPI service rather than connecting directly to SQLite from the frontend.

#### Module A — Hospital Situation Overview

Display:

- Current incident status.
- Affected departments.
- Reported unavailable systems.
- Unresolved operational issues.
- Pending reports.
- Recommendations awaiting approval.
- NEXUS service health.
- Current operating mode.

The mode indicator must make clear whether the platform is processing reports, queueing for sync or waiting for the AI provider.

#### Module B — Incident Correlation Centre

Display:

- Incoming reports and their timestamps.
- Related / grouped reports.
- Potential common disruptions.
- Affected systems.
- Confidence level and supporting evidence.
- Conflicting reports.
- Reports awaiting verification.

Allow the reviewer to open the underlying reports from a finding.

#### Module C — Department Operations Board

For every department, display:

- Department name.
- System availability.
- Operational status.
- Downtime procedure status.
- Outstanding issues.
- Last update / verification time.

**System status and operational status must be separate columns and separate data fields.** Example: EHR unavailable; ICU monitoring reported operational; central record access still affected.

#### Module D — AI Crisis Assessment

Display:

- Consolidated incident assessment.
- Affected systems and departments.
- Dependency paths.
- Confirmed impacts.
- Potential impacts.
- Contradictions.
- Missing information.
- Operational bottlenecks.
- Evidence-based confidence / evidence state.

Every important conclusion must be traceable to the reports or verified information that support it.

#### Module E — Action and Human Approval Centre

Each recommendation should show:

- Recommendation text.
- Reason.
- Supporting evidence.
- Responsible department.
- Priority.
- Approval status.
- Assigned owner.
- Progress status.
- Created / updated timestamp.

Support these approval statuses:

- `AWAITING_APPROVAL`
- `APPROVED`
- `REJECTED`

Support these action progress statuses:

- `NOT_STARTED`
- `IN_PROGRESS`
- `COMPLETED`
- `BLOCKED`

Do not combine approval and progress into one field. A recommendation may be approved but not started, or rejected and therefore not actionable.

#### Module F — Recovery and Audit Centre

Display:

- Recovery activities.
- Department restoration confirmations.
- Pending reconciliation tasks.
- Patient movement documentation gaps (synthetic workflow indicators only).
- Admission and discharge reconciliation.
- Pharmacy downtime records requiring reconciliation.
- Laboratory orders/results requiring reconciliation (no diagnostic interpretation).
- Approval history, human corrections and audit timeline.

IT/security teams remain responsible for system restoration and validation. NEXUS must not independently declare a compromised system safe to reconnect.

### 11.13 Human feedback workflow

Example:

- Original AI finding: “Pharmacy manual downtime procedure may need activation.”
- Human correction: “Manual procedure is already active. The remaining issue is insufficient staffing.”

Required behaviour:

1. Show the original finding unchanged.
2. Allow an authorised demo reviewer to enter a correction and verification status.
3. Store correction, reviewer role, timestamp, related finding and supporting note.
4. Retrieve verified corrections during subsequent assessments.
5. Update the next assessment so it does not repeat the outdated recommendation.
6. Keep the audit trail of the original finding and correction.

**Do not claim that the LLM model has been retrained.** The prototype improves by retrieving persisted, verified operational context for future assessments.

### 11.14 Human approval and action tracking

Allow authorised users to:

- Review recommendations and evidence.
- Approve or reject recommendations.
- Add a reason or comment.
- Assign a responsible department / owner.
- Track action progress.
- Mark an action completed only after a human confirmation.
- Review the action and approval history.

### 11.15 Member 2 deliverables

1. Eight specialised agent modules.
2. Shared agent input/output schemas.
3. LangGraph orchestration workflow.
4. Evidence-based consolidated crisis assessment.
5. Contradiction and missing-information handling.
6. Six-module Streamlit dashboard.
7. Incident correlation and dependency views.
8. Human feedback and correction UI.
9. Human approval and action tracking UI.
10. Recovery and audit UI.
11. AI provider adapter, error handling and agent tests.

---

# PART E — SHARED CONTRACTS AND DATA MODEL

## 12. Shared Integration Rules

These rules are mandatory for both members:

1. Agree on API request/response formats before parallel implementation.
2. Keep the FastAPI backend as the system of record for persisted entities.
3. Streamlit must call FastAPI endpoints; it should not manipulate the SQLite database directly.
4. AI agents receive explicit structured context and return validated structured outputs.
5. AI findings, feedback and recommendations must be persisted through agreed backend interfaces.
6. Keep raw reports, AI findings and human corrections as distinct records.
7. Use the same enum/status spelling in backend, agent schemas and frontend.
8. Include stable IDs in every cross-module reference.
9. Keep timestamps timezone-aware; store them consistently (prefer UTC internally) and render local display time in the UI.
10. Use idempotency keys for report submission and synchronisation.
11. Every important assessment statement must have evidence references or explicitly state that evidence is missing.
12. Integrate frequently; do not wait until the final day to connect all components.

## 13. Shared Status Enumerations

Use these exact canonical values unless both members agree to change them before implementation.

### Incident report status

- `RECEIVED`
- `VALIDATED`
- `NEEDS_CLARIFICATION`
- `DUPLICATE_CANDIDATE`
- `LINKED_TO_INCIDENT`

### Verification / evidence status

- `CONFIRMED`
- `REPORTED`
- `POTENTIAL`
- `UNVERIFIED`
- `CONTRADICTED`
- `NEEDS_VERIFICATION`

### System availability

- `AVAILABLE`
- `DEGRADED`
- `UNAVAILABLE`
- `UNKNOWN`

### Department operational status

- `OPERATIONAL`
- `LIMITED_OPERATION`
- `DISRUPTED`
- `UNKNOWN`

### Downtime procedure status

- `NOT_ACTIVATED`
- `ACTIVE`
- `NOT_REQUIRED`
- `UNKNOWN`

### Recommendation approval status

- `AWAITING_APPROVAL`
- `APPROVED`
- `REJECTED`

### Action progress status

- `NOT_STARTED`
- `IN_PROGRESS`
- `COMPLETED`
- `BLOCKED`

### Platform operating mode

- `CONNECTED`
- `OFFLINE`
- `AI_UNAVAILABLE`

### Synchronisation status

- `PENDING`
- `SYNCING`
- `SYNCED`
- `FAILED`

## 14. Canonical Data Objects

The following are logical fields for the shared contracts. They can be implemented as Pydantic / SQLModel models. Add fields only when needed and inform both members when a contract changes.

### 14.1 Incident report

| Field | Type / example | Notes |
|---|---|---|
| `report_id` | UUID string | Stable unique ID |
| `department_id` | string | Reporting department |
| `system_id` | string or null | System reported as affected |
| `occurred_at` | ISO-8601 datetime | Reported event time |
| `reported_at` | ISO-8601 datetime | NEXUS receipt time |
| `description` | string | What was observed |
| `severity` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, `UNKNOWN` | Operational report severity; not a clinical severity score |
| `source` | string | e.g. manual entry / approved upload |
| `verification_status` | enum | From evidence status list |
| `operational_impact` | string or null | Reported workflow impact |
| `workaround_status` | string or null | Reported workaround / downtime process |
| `additional_information_required` | string or null | Missing details |
| `report_status` | enum | From report status list |
| `idempotency_key` | string | Prevent duplicate retry writes |
| `sync_status` | enum | Used for offline queue state |

### 14.2 Consolidated incident

- `incident_id`
- `title`
- `summary`
- `related_report_ids[]`
- `affected_system_ids[]`
- `affected_department_ids[]`
- `possible_common_cause` (hypothesis, not a confirmed cause unless verified)
- `evidence_status`
- `confidence_level` (`LOW`, `MEDIUM`, `HIGH`) and `confidence_basis`
- `contradictory_report_ids[]`
- `missing_information[]`
- `created_at`, `updated_at`

### 14.3 Agent finding

- `finding_id`
- `assessment_id`
- `agent_name`
- `finding_type`
- `statement`
- `evidence_status`
- `evidence_refs[]` (report IDs, graph refs or feedback IDs)
- `confidence_level`
- `confidence_basis`
- `needs_verification` (boolean)
- `created_at`

### 14.4 Recommendation

- `recommendation_id`
- `assessment_id`
- `title`
- `description`
- `reason`
- `evidence_refs[]`
- `responsible_department_id`
- `priority` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`)
- `approval_status`
- `approval_actor` (nullable)
- `approval_comment` (nullable)
- `approved_at` / `rejected_at` (nullable)
- `created_at`, `updated_at`

A recommendation is a proposal for a human. It is not an executed action.

### 14.5 Human feedback / correction

- `feedback_id`
- `finding_id`
- `original_finding_snapshot`
- `correction_text`
- `verified_status`
- `reviewer_role`
- `reviewer_label` (demo identity only unless real authentication exists)
- `created_at`
- `related_department_id`
- `supersedes_finding` (boolean or reference)

### 14.6 Action

- `action_id`
- `recommendation_id`
- `title`
- `assigned_department_id`
- `assigned_owner_label`
- `approval_status`
- `progress_status`
- `progress_note`
- `created_at`, `updated_at`, `completed_at` (nullable)

### 14.7 Audit event

- `audit_event_id`
- `event_type`
- `entity_type`
- `entity_id`
- `actor_label` / `actor_role`
- `event_timestamp`
- `details` (structured JSON)

### 14.8 Resilience state

- `mode`
- `api_status`
- `ai_provider_status`
- `reporting_channel_status`
- `queued_report_count`
- `pending_assessment_count`
- `failed_sync_count`
- `last_successful_sync_at`
- `last_health_check_at`

## 15. Database Tables and Relationships

Recommended initial tables:

| Table | Purpose | Key links |
|---|---|---|
| `departments` | Hospital departments | Referenced by reports, status, actions |
| `hospital_systems` | EHR, ADT, LIS etc. | Referenced by reports and graph |
| `workflows` | Admission, lab processing etc. | Linked to graph relationships |
| `resources` | Paper forms, printers, workstations, staffing resources | Linked to resource findings |
| `dependency_edges` | Persisted graph definition or graph metadata | Links source and target nodes |
| `incident_reports` | Raw submitted reports | Links to department and system |
| `consolidated_incidents` | Related report groups | Links to raw reports |
| `assessments` | One full assessment execution | Links to incident and findings |
| `agent_findings` | Structured individual agent findings | Links to assessment |
| `recommendations` | Human-reviewable recommendations | Links to assessment |
| `human_feedback` | Human corrections | Links to findings |
| `actions` | Approved action tracking | Links to recommendations |
| `audit_events` | Append-oriented activity history | Links to entity IDs |
| `platform_state` | Current operating mode and service state | Usually one current record plus history if needed |
| `sync_queue` | Offline/pending submissions | Links to report IDs / idempotency keys |

Keep the graph in NetworkX in memory for traversal and store its authoritative initial definition in JSON. A relational copy of nodes/edges may be added if useful for queries, but do not create two unsynchronised sources of truth.

---

# PART F — API CONTRACT

## 16. API Design

**Base path:** `/api/v1`  
**API docs:** FastAPI Swagger UI at `/docs` during local development.  
**JSON convention:** snake_case keys.  
**Time convention:** ISO-8601 timestamps with timezone offsets; store timestamps consistently.  
**IDs:** UUID strings or another stable agreed format.

### 16.1 Initial endpoints

| Method | Endpoint | Purpose | Primary owner |
|---|---|---|---|
| `GET` | `/health` | Backend health | Sai |
| `GET` | `/api/v1/resilience/status` | Operating mode, AI/provider, queue and sync status | Sai |
| `POST` | `/api/v1/reports` | Submit incident report | Sai |
| `GET` | `/api/v1/reports` | List/filter reports | Sai |
| `GET` | `/api/v1/reports/{report_id}` | Retrieve one report | Sai |
| `PATCH` | `/api/v1/reports/{report_id}` | Add permitted metadata/update | Sai |
| `GET` | `/api/v1/departments` | List departments and statuses | Sai |
| `GET` | `/api/v1/systems` | List hospital systems | Sai |
| `GET` | `/api/v1/dependencies/{node_id}` | Return graph neighbourhood/paths | Sai |
| `POST` | `/api/v1/assessments` | Request an assessment for reports/incident | Sai route + Sanskaar workflow |
| `GET` | `/api/v1/assessments/{assessment_id}` | Retrieve assessment and findings | Sai route + Sanskaar output contract |
| `GET` | `/api/v1/incidents` | List consolidated incidents | Sai |
| `GET` | `/api/v1/incidents/{incident_id}` | Retrieve consolidated incident | Sai |
| `POST` | `/api/v1/feedback` | Save human correction | Sai persistence + Sanskaar UI |
| `GET` | `/api/v1/feedback` | Retrieve relevant verified corrections | Sai persistence + Sanskaar workflow |
| `POST` | `/api/v1/recommendations/{recommendation_id}/decision` | Approve/reject recommendation | Sai API + Sanskaar UI |
| `POST` | `/api/v1/actions` | Create/assign an action from an approved recommendation | Sai API + Sanskaar UI |
| `PATCH` | `/api/v1/actions/{action_id}` | Update action progress | Sai API + Sanskaar UI |
| `GET` | `/api/v1/audit` | Retrieve audit timeline | Sai API + Sanskaar UI |
| `POST` | `/api/v1/sync` | Process queued offline reports (prototype simulation) | Sai |

### 16.2 Assessment request example

```json
{
  "incident_id": "INC-0001",
  "report_ids": ["RPT-0001", "RPT-0002", "RPT-0003"],
  "include_verified_feedback": true,
  "requested_by": "Incident Commander"
}
```

### 16.3 Assessment response example

```json
{
  "assessment_id": "ASM-0001",
  "incident_id": "INC-0001",
  "status": "COMPLETED",
  "summary": "Multiple departments report access failures that may share an infrastructure dependency. Root cause is unconfirmed.",
  "confirmed_impacts": [],
  "potential_impacts": [
    {
      "department_id": "DEPT-ED",
      "workflow_id": "WF-ADMISSION",
      "statement": "Emergency admission workflow may be affected by the reported ADT outage.",
      "evidence_refs": ["RPT-0001", "GRAPH-ADT-ED-01"],
      "evidence_status": "POTENTIAL",
      "needs_verification": true
    }
  ],
  "contradictions": [],
  "missing_information": ["Confirm whether the approved admission downtime procedure is active."],
  "recommendations": [],
  "created_at": "2026-12-01T08:00:00Z"
}
```

The IDs and values above are examples only. The CLI must not hard-code them as production facts.

### 16.4 Error response convention

Use a predictable shape, for example:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "The report is missing a reporting department.",
    "details": {"field": "department_id"}
  }
}
```

Use appropriate HTTP status codes. Do not return stack traces or secrets to the frontend.

### 16.5 Ownership split for the assessment endpoint

- Sai owns the FastAPI route, request validation, loading of reports/context, calling the agreed orchestration service interface, persistence and response retrieval.
- Sanskaar owns the LangGraph workflow, agent schemas, orchestration nodes, provider adapter and structured assessment output.
- Both agree on the interface before implementation. The route must not contain all agent logic; agent code must not open its own database connection or bypass backend persistence.

---

# PART G — REPOSITORY LAYOUT AND DEVELOPMENT PRACTICES

## 17. Suggested Repository Structure

Adapt to the current repository if it already has a sensible structure. This is a recommended layout, not a reason to rewrite an existing project unnecessarily.

```text
nexus/
├── README.md
├── NEXUS_Team_Roles_Architecture_and_CLI_Implementation_Guide.md
├── pyproject.toml                 # or requirements.txt; agree on one dependency manager
├── .env.example
├── .gitignore
├── data/
│   └── synthetic/
│       ├── departments.json
│       ├── systems.json
│       ├── workflows.json
│       ├── resources.json
│       ├── dependencies.json
│       └── incident_scenarios.json
├── backend/
│   └── app/
│       ├── main.py
│       ├── core/
│       │   ├── config.py
│       │   ├── logging.py
│       │   └── errors.py
│       ├── api/
│       │   └── v1/
│       │       ├── router.py
│       │       ├── reports.py
│       │       ├── incidents.py
│       │       ├── assessments.py
│       │       ├── departments.py
│       │       ├── feedback.py
│       │       ├── recommendations.py
│       │       ├── actions.py
│       │       ├── audit.py
│       │       ├── resilience.py
│       │       └── sync.py
│       ├── db/
│       │   ├── session.py
│       │   └── init_db.py
│       ├── models/
│       │   ├── department.py
│       │   ├── system.py
│       │   ├── incident.py
│       │   ├── assessment.py
│       │   ├── recommendation.py
│       │   ├── feedback.py
│       │   ├── action.py
│       │   └── audit.py
│       ├── schemas/
│       │   ├── common.py
│       │   ├── report.py
│       │   ├── assessment.py
│       │   ├── feedback.py
│       │   ├── action.py
│       │   └── resilience.py
│       ├── repositories/
│       ├── services/
│       │   ├── incident_service.py
│       │   ├── assessment_service.py
│       │   ├── feedback_service.py
│       │   ├── action_service.py
│       │   ├── audit_service.py
│       │   ├── resilience_service.py
│       │   └── sync_service.py
│       └── graph/
│           ├── loader.py
│           ├── dependency_service.py
│           └── validation.py
├── ai/
│   ├── __init__.py
│   ├── state.py
│   ├── schemas.py
│   ├── workflow.py
│   ├── llm_provider.py
│   ├── prompts/
│   │   ├── incident_intelligence.md
│   │   ├── department_impact.md
│   │   ├── patient_operations.md
│   │   ├── pharmacy_continuity.md
│   │   ├── laboratory_coordination.md
│   │   ├── resource_coordination.md
│   │   ├── crisis_coordinator.md
│   │   └── resilience_communication.md
│   └── agents/
│       ├── incident_intelligence.py
│       ├── department_impact.py
│       ├── patient_operations.py
│       ├── pharmacy_continuity.py
│       ├── laboratory_coordination.py
│       ├── resource_coordination.py
│       ├── crisis_coordinator.py
│       └── resilience_communication.py
├── frontend/
│   ├── streamlit_app.py
│   ├── api_client.py
│   ├── components/
│   ├── pages/
│   │   ├── overview.py
│   │   ├── incident_correlation.py
│   │   ├── department_operations.py
│   │   ├── crisis_assessment.py
│   │   ├── action_approval.py
│   │   └── recovery_audit.py
│   └── styles/
├── tests/
│   ├── backend/
│   ├── graph/
│   ├── agents/
│   ├── integration/
│   └── scenarios/
└── scripts/
    ├── seed_demo_data.py
    └── run_demo.py
```

### 17.1 File ownership guide

| Area | Owner | Notes |
|---|---|---|
| `backend/app/api/`, `db/`, `models/`, `repositories/`, `services/`, `graph/` | Sai | Backend and system-of-record logic |
| `data/synthetic/` | Sai, reviewed by Sanskaar | Dataset and dependency graph source |
| `ai/` | Sanskaar | Agent implementation and orchestration |
| `frontend/` | Sanskaar | Streamlit pages and API client |
| API schemas under `backend/app/schemas/` | Sai, jointly reviewed | Canonical HTTP contract |
| Agent schemas under `ai/schemas.py` | Sanskaar, jointly reviewed | Must map cleanly to API assessment output |
| `tests/integration/`, `README.md`, run scripts | Both | Shared end-to-end ownership |

Do not create two competing copies of the same API model. If agent-specific structures differ from external API structures, add an explicit mapper/serializer.

## 18. Git and Collaboration Workflow

- Keep one shared main branch and short-lived feature branches.
- Use descriptive branch names, for example `feat/backend-reports`, `feat/dependency-graph`, `feat/agent-orchestration`, `feat/streamlit-dashboard`.
- Make small commits with clear messages.
- Pull/rebase regularly before integrating shared files.
- Do not commit `.env`, provider keys, local databases containing anything sensitive, or real hospital data.
- Do not both edit the same schema/router file at the same time without coordinating.
- When one member changes a contract, update this guide or the dedicated API schema documentation and notify the other member.
- Run tests and lint checks before merging.

---

# PART H — IMPLEMENTATION PLAN

## 19. First Integration Meeting — Decisions to Finalise

Before parallel development, both members should explicitly agree on:

1. Repository layout and Python version supported by the selected libraries.
2. Dependency management approach (`pyproject.toml` or `requirements.txt`).
3. SQLModel or SQLAlchemy + Pydantic.
4. Exact LLM provider and model available to the team.
5. LangGraph graph state and agent output schema.
6. API endpoint names and canonical enumerations in this guide.
7. How the assessment route calls the orchestration workflow.
8. How verified corrections are retrieved and passed into the assessment.
9. How offline and provider-unavailable modes are simulated.
10. What is in scope for the final demo and what remains a documented limitation.

## 20. Three-Day Prototype Schedule

This schedule is a proposed work split based on the supplied responsibility document. If the team has more time, deepen testing and reliability rather than expanding the feature list prematurely.

### Day 1 — Foundation and Initial Functionality

**Sai Teja Reddy**

- Inspect the repo and establish the agreed backend structure.
- Configure FastAPI and database connection.
- Create core data models and initial SQLite database.
- Prepare synthetic hospital departments, systems and workflows.
- Implement report submission and retrieval.
- Load the initial NetworkX dependency graph.
- Implement basic operating-mode state.

**Sanskaar Singh**

- Set up the Streamlit application and navigation.
- Build the six dashboard page skeletons.
- Define agent input/output schemas and LangGraph state.
- Implement the initial Incident Intelligence Agent.
- Implement the initial Department Impact Assessment Agent.
- Add API client placeholders/adapters against the agreed contract.

**Joint acceptance checkpoint**

A user can submit a synthetic report; the report is stored; the dashboard can retrieve and display it; the dependency dataset loads; the UI visibly distinguishes operating mode.

### Day 2 — Multi-Agent Intelligence and Integration

**Sai Teja Reddy**

- Complete incident and department APIs.
- Complete graph traversal and dependency response format.
- Add assessment persistence models and endpoints.
- Add services for feedback, recommendation and action persistence.
- Provide stable structured context to the AI workflow.

**Sanskaar Singh**

- Implement all eight agent modules at a prototype-appropriate level.
- Connect agent nodes through LangGraph.
- Implement central crisis reasoning.
- Integrate graph paths and report evidence into the assessment.
- Add confidence basis, contradictions and missing information.
- Return a validated assessment object.

**Joint acceptance checkpoint**

Multiple reports can be grouped into a possible common disruption and turned into one assessment showing direct/confirmed versus potential impacts, evidence, uncertainties and missing information.

### Day 3 — Human Control, Resilience and Final Demonstration

**Sai Teja Reddy**

- Complete offline report queueing and idempotent sync simulation.
- Complete AI-unavailable pending assessment handling.
- Complete feedback, approval, action and audit persistence.
- Verify API failure paths and database consistency.

**Sanskaar Singh**

- Complete recommendation review and approve/reject UI.
- Complete assignment and action tracking UI.
- Complete human feedback/correction interface.
- Complete recovery and audit dashboard.
- Improve layout, labels, charts and evidence drill-down.

**Joint acceptance checkpoint**

Run the complete synthetic demo: incident reports → correlation → dependency assessment → human correction → changed next assessment → human approval/action tracking → offline queue/sync simulation → recovery checklist and audit history.

## 21. Development Order and Dependencies

Do not build all screens and all agents in isolation. Use this dependency order:

1. **Agree shared contracts.** Both members agree enums, IDs, schemas and API paths.
2. **Create synthetic data.** Sai provides stable departments, systems, workflows and graph IDs; Sanskaar uses the same IDs in agent tests.
3. **Build incident persistence and API.** Sai provides working report endpoints.
4. **Build dashboard skeleton and API client.** Sanskaar consumes real API responses as soon as they exist.
5. **Build graph service.** Sai returns structured graph context; Sanskaar uses it in impact assessment.
6. **Build incident intelligence and impact agents.** Start with simple deterministic cases; add LLM extraction/reasoning where it helps.
7. **Build domain agents and coordinator.** Add only the relevant agent nodes for each case.
8. **Persist assessments.** Agree the contract and store the validated result through backend services.
9. **Add human feedback and approval.** Persist every action and correction.
10. **Add resilience simulation and recovery view.** Verify that pending reports are never misrepresented as analysed.
11. **Run end-to-end and failure tests.** Fix correctness before visual polish.

---

# PART I — TESTING AND DEMONSTRATION

## 22. Core Synthetic Incident Scenario

Use one coherent scenario based on the supplied project brief. Times below are illustrative synthetic scenario times.

| Time | Department | Synthetic report |
|---|---|---|
| 09:15 | Emergency Department | EHR and digital admission workflow unavailable |
| 09:18 | Laboratory | LIS unavailable; test orders/results delayed |
| 09:20 | Pharmacy | Electronic medication-order information inaccessible |
| 09:23 | Administration | Admission and discharge workflows disrupted |
| 09:26 | ICU | Monitoring reported operational, but central EHR access unavailable |
| 09:30 | Radiology | Imaging workflow access interrupted |
| 09:35 | Human Resources | Staffing availability information incomplete |

### Expected intelligence behaviour

- Do not treat these as seven unrelated events by default.
- Identify a possible common infrastructure disruption, but do not assert a root cause without evidence.
- Identify EHR, LIS, pharmacy system and ADT as reported affected systems.
- Map likely downstream workflow dependencies.
- Keep ICU monitoring status separate from EHR record access.
- Ask for verification of department continuity procedures and outstanding issues.
- Show contradictions and missing information if reports conflict.
- Generate recommendations only for human review.

## 23. Essential Test Cases

| Test | Expected result |
|---|---|
| Submit valid report | Report stored and retrievable |
| Submit report missing department | Validation error; no invalid record |
| Retry report with same idempotency key | No duplicate report created |
| Submit multiple reports in short time window | Correlation candidate with evidence refs |
| Report EHR outage | Graph returns dependent workflows/departments as potential, not automatically confirmed outages |
| Report ICU monitoring operational while EHR unavailable | Dashboard shows system and operational status separately |
| Conflicting department reports | Contradiction flagged and shown for verification |
| Human corrects pharmacy downtime status | Correction persisted; next assessment retrieves it |
| Recommendation approved | Approval status changes; action is not automatically completed |
| Action marked completed | Completion recorded with actor and timestamp |
| AI provider unavailable | Reports still persist; new assessments remain pending |
| Offline mode | Reports queue and are not claimed as cloud-analysed |
| Connectivity restored | Queued reports sync without duplicates |
| Recovery confirmation | Department restoration and reconciliation tasks are traceable |
| Audit lookup | Important report, feedback, approval and action changes appear in history |

## 24. Suggested Measurable Demo Results

The project brief proposes measuring the same synthetic scenario with a manual baseline and the NEXUS prototype. Its example targets are proposals, not validated industry benchmarks.

| Measurement | Example manual baseline | Example prototype target |
|---|---:|---:|
| Consolidating multiple incident reports | 20 minutes | 10 minutes |
| Identifying potentially affected departments | 15 minutes | 5 minutes |
| Preparing initial operational assessment | 20 minutes | 8 minutes |
| Finding contradictory reports | Manual review | Automatically flagged for review |
| Reusing human corrections | Manual tracking | Persisted and retrieved |
| Reporting during simulated connectivity loss | No central reporting | Offline capture and later synchronisation |

Measure actual run times during the demo. Do not present proposed targets as observed results unless they have been measured.

## 25. Five-Minute Demo Flow

### Scene 1 — The crisis (0:00–0:45)

Introduce fictional CityCare Multispecialty Hospital. Trigger a simulated cyber-related infrastructure disruption. Submit EHR, LIS, pharmacy and ADT reports. Explain that the reports arrive separately.

### Scene 2 — AI incident intelligence (0:45–1:45)

Run the assessment. Show related reports, a possible common disruption, affected systems, dependency graph, confirmed versus potential impacts and missing information. Explain that NEXUS does not assume every connected department has stopped operating.

### Scene 3 — Operational coordination (1:45–2:45)

Show department board. Demonstrate pharmacy manual process already active, laboratory reporting delayed, ICU monitoring still operational and Emergency admission documentation requiring reconciliation. Show consolidated recommendations.

### Scene 4 — Human feedback (2:45–3:30)

A Pharmacy Manager corrects the finding: manual procedure is already active; staffing is the remaining issue. Save the correction, rerun assessment and show the changed recommendation.

### Scene 5 — Resilience test (3:30–4:30)

Switch to simulated Hospital Internet Down / Offline Continuity Mode. Show cloud AI unavailable, local/prototype report queue and pending sync. Restore connectivity and show queued reports synchronising. Optionally show AI Provider Unavailable with reports still accepted and pending assessment state.

### Scene 6 — Recovery and close (4:30–5:00)

Show incident timeline, approved actions, outstanding issues, restoration confirmations, recovery reconciliation checklist and audit trail.

**Closing statement:** “NEXUS does not replace a hospital's clinical teams or cybersecurity response team. It provides an independent intelligence and coordination layer that helps hospital leadership understand operational disruption, coordinate continuity measures and maintain visibility when primary digital infrastructure becomes unavailable.”

---

# PART J — DEFINITION OF DONE

## 26. Backend Done Criteria — Sai

- [ ] FastAPI starts with a documented command.
- [ ] SQLite tables initialise and persist data across restarts.
- [ ] Synthetic hospital dataset loads reproducibly.
- [ ] Report create/list/get flows work.
- [ ] Validation and duplicate/idempotency handling work.
- [ ] Dependency graph loads and returns valid direct/indirect relationships.
- [ ] Graph output distinguishes relationship from confirmed outage.
- [ ] Assessment results can be persisted and retrieved.
- [ ] Feedback, decisions, actions and audit events persist.
- [ ] Offline queue and sync simulation works without duplicate writes.
- [ ] AI provider unavailable state does not block report capture.
- [ ] API tests pass.

## 27. AI and Frontend Done Criteria — Sanskaar

- [ ] All eight named agent modules exist and have defined schemas.
- [ ] Orchestrator invokes the appropriate nodes and handles errors.
- [ ] Assessment output is structured and validated.
- [ ] Findings carry evidence references and explicit uncertainty.
- [ ] Potential impact is never silently upgraded to confirmed impact.
- [ ] Contradictions and missing information are surfaced.
- [ ] Six dashboard modules work using backend API data.
- [ ] System and department operational status remain separate.
- [ ] Recommendation approval is separate from action completion.
- [ ] Human correction is saved and retrieved in later assessments.
- [ ] Provider failure is visibly handled; no false success state.
- [ ] UI tests / manual checks cover all core user flows.

## 28. Joint End-to-End Done Criteria

- [ ] Both members can explain the full architecture and incident lifecycle.
- [ ] Dashboard, API, database, graph and agent workflow are integrated.
- [ ] Full synthetic incident scenario runs from report to recovery checklist.
- [ ] Human correction changes a subsequent assessment.
- [ ] Human approval and action tracking are auditable.
- [ ] Offline mode and AI-unavailable mode are clearly distinguished.
- [ ] No prohibited clinical or cyber-remediation behaviour is present.
- [ ] Demo uses synthetic data only.
- [ ] The team does not claim production-grade hospital security or clinical continuity.

---

# PART K — CODING CLI / AI AGENT INSTRUCTIONS

## 29. Master Prompt for a Coding CLI

Copy the block below into the coding CLI after placing this guide in the repository root. The CLI should inspect the repository first and then work in small, reviewable steps.

```text
You are the implementation engineer for NEXUS, an AI-powered hospital cyber crisis intelligence and operational continuity prototype.

SOURCE OF TRUTH
- Read the complete file: NEXUS_Team_Roles_Architecture_and_CLI_Implementation_Guide.md.
- Follow its product definition, team ownership, architecture, API contracts, status enums, data boundaries, safety boundaries, testing criteria and implementation sequence.
- Member 1 is Sai Teja Reddy and owns FastAPI, database, synthetic data, NetworkX dependency graph, resilience infrastructure, persistence and audit.
- Member 2 is Sanskaar Singh and owns the eight AI agents, LangGraph orchestration, crisis assessment, Streamlit dashboard, human feedback, approval and recovery interfaces.
- Do not reassign ownership or silently change shared contracts.

FIRST ACTION — REPOSITORY INSPECTION
1. Inspect the current repository tree, README, dependency files, existing entry points, environment configuration and tests.
2. Identify existing working code and reuse it where appropriate.
3. Compare the repository with the suggested structure in the guide. Do not rewrite the repository just to match the suggested tree.
4. Report the current state: what already exists, what is missing, what is broken, and which files are likely to change.
5. Identify any contract conflicts before implementation. Do not invent undocumented behaviour.

IMPLEMENTATION RULES
- Implement incrementally in small, testable milestones.
- Keep the application runnable after every milestone.
- Do not delete, replace or broadly refactor existing files without first understanding their purpose.
- Do not fabricate real hospital integrations, real patient records, real clinical workflows or production security guarantees.
- Use synthetic CityCare Multispecialty Hospital data only.
- Never implement diagnosis, prescribing, medication approval, autonomous patient transfer, patient-record modification, network isolation, malware removal, system shutdown or automatic infrastructure restoration.
- All operational recommendations must require human review. Approval must remain distinct from execution/completion.
- Keep raw incident reports, AI findings and human corrections as separate records.
- Make every important AI finding traceable to report IDs, dependency graph references or verified human feedback.
- Do not state that an LLM has been retrained. Human feedback improves later assessments by persisted retrieval.
- In offline mode, queue reports and defer cloud AI analysis. Do not claim cloud agents continue during complete connectivity loss.
- If the AI provider fails, report capture and persistence must still work and assessments must remain pending.
- Keep secrets in environment variables. Create or update .env.example with placeholder names only; never write actual keys.
- Use clear types, validation, logging, error handling and tests.
- Use the exact agreed status enums and endpoint paths from the guide.
- Do not introduce optional infrastructure such as Neo4j, Redis, PostgreSQL, Docker or a message broker unless the team explicitly approves the need.

TEAM FILE OWNERSHIP
- Backend/API/database/graph/resilience files belong to Sai Teja Reddy.
- AI agents/orchestration/Streamlit files belong to Sanskaar Singh.
- API contracts, integration tests, README and demo scripts are shared and must be reviewed by both.
- If you are asked to work on one member's area, do not modify the other member's area except for a clearly necessary integration change. Explain the integration change.

MILESTONE ORDER
1. Repository audit and implementation plan.
2. Agree shared schemas, IDs, status enums and API contracts.
3. Synthetic departments/systems/workflows and dependency graph data.
4. FastAPI + SQLite incident report create/list/get endpoints.
5. Streamlit shell and API client.
6. NetworkX dependency query service.
7. Incident Intelligence and Department Impact agents.
8. Remaining specialised agents and central crisis coordinator.
9. Structured assessment persistence and display.
10. Human feedback persistence/retrieval and changed subsequent assessment.
11. Human approval, action progress and audit trail.
12. Offline queue/synchronisation and AI-provider-unavailable behaviour.
13. End-to-end tests and five-minute demo flow.

FOR EACH MILESTONE
- State the goal and files to be changed.
- Implement only that milestone.
- Run relevant tests, type/lint checks and startup checks.
- Show the commands run and their results.
- List completed items, known limitations and next dependencies.
- Do not claim a feature is complete if it is only a UI mock or hard-coded placeholder.

START NOW
Begin with the repository inspection only. Do not make broad code changes in the first pass. Return a concise repository assessment and a milestone plan mapped to the ownership in this document. Then wait for the developer's next instruction before modifying files.
```

## 30. Useful Local Commands (Adapt to the Chosen Dependency Manager)

Examples only; update them to match the actual repository and dependency manager.

```bash
# Create and activate a virtual environment (commands vary by OS)
python -m venv .venv

# Install dependencies if using requirements.txt
pip install -r requirements.txt

# Start the backend
uvicorn backend.app.main:app --reload

# Open FastAPI API documentation
# http://127.0.0.1:8000/docs

# Start Streamlit (adjust path to actual entry point)
streamlit run frontend/streamlit_app.py

# Run tests
pytest -q

# Run lint / formatting checks
ruff check .
ruff format --check .
```

If package imports require it, configure the project package path or run commands from the repository root using the actual module path. Do not blindly copy a command that does not match the repository layout.

---

# PART L — OFFICIAL TOOL DOCUMENTATION

Use official documentation as the primary reference when implementing library features. Confirm compatibility and pin versions in the project's dependency file.

- [FastAPI documentation](https://fastapi.tiangolo.com/)
- [FastAPI SQL database tutorial](https://fastapi.tiangolo.com/tutorial/sql-databases/)
- [Pydantic documentation](https://docs.pydantic.dev/)
- [SQLModel documentation](https://sqlmodel.tiangolo.com/)
- [SQLite documentation](https://www.sqlite.org/docs.html)
- [NetworkX documentation](https://networkx.org/documentation/stable/)
- [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)
- [LangGraph graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [Streamlit documentation](https://docs.streamlit.io/)
- [Streamlit multipage apps](https://docs.streamlit.io/develop/concepts/multipage-apps/overview)
- [Plotly Python documentation](https://plotly.com/python/)
- [pytest documentation](https://docs.pytest.org/)
- [HTTPX documentation](https://www.python-httpx.org/)
- [Ruff documentation](https://docs.astral.sh/ruff/)

---

# FINAL TEAM AGREEMENT CHECKLIST

Before coding begins, both members should confirm:

- [ ] Sai Teja Reddy accepts Member 1 ownership.
- [ ] Sanskaar Singh accepts Member 2 ownership.
- [ ] Both understand the end-to-end NEXUS flow.
- [ ] Both agree to the recommended technology stack or record approved substitutions.
- [ ] API contracts and canonical status values are agreed.
- [ ] Agent input/output schemas are agreed.
- [ ] Synthetic hospital dataset and graph IDs are agreed.
- [ ] Integration and test checkpoints are scheduled.
- [ ] Project boundaries and human-approval requirements are understood.
- [ ] The three-day target is treated as a prototype demonstration, not a production deployment.

**End of implementation guide.**
