# NEXUS — Project Overview

> **Independent Intelligence for Hospital Crisis Continuity.**
>
> NEXUS is an independently operated, multi-agent AI crisis coordination platform that helps hospitals correlate cyber-related operational disruptions, understand cross-department dependencies, coordinate approved continuity measures and maintain operational visibility when primary hospital IT infrastructure becomes unavailable.

*Source: `Nexus1.pdf` (project specification). This document restates that specification; it adds no functionality and changes no requirements.*

| | |
|---|---|
| **Project name** | NEXUS – AI-Powered Hospital Cyber Crisis Intelligence & Operational Continuity Platform |
| **Category** | Healthcare · Agentic AI · Cyber Resilience · Business Continuity |
| **Primary user** | Hospital Emergency Operations Coordinator / Hospital Incident Commander |
| **Objective** | Help hospitals maintain operational visibility, coordinate continuity measures and manage recovery when cyberattacks or major IT disruptions make their primary digital infrastructure unavailable |
| **Context** | Three-day hackathon prototype using synthetic data |

---

## Table of Contents

1. [The Problem](#1-the-problem)
2. [The Proposed Solution](#2-the-proposed-solution)
3. [The Hospital Scenario](#3-the-hospital-scenario)
4. [System Architecture](#4-system-architecture)
5. [Three Operating Modes](#5-three-operating-modes)
6. [Resilience Requirements](#6-resilience-requirements)
7. [The Eight AI Agents](#7-the-eight-ai-agents)
8. [Hospital Dependency Intelligence Graph](#8-hospital-dependency-intelligence-graph)
9. [Dashboard Modules](#9-dashboard-modules)
10. [Human Approval and Feedback](#10-human-approval-and-feedback)
11. [End-to-End Workflow](#11-end-to-end-workflow)
12. [Technology Stack](#12-technology-stack)
13. [Data Model and Sample Dataset](#13-data-model-and-sample-dataset)
14. [Three-Day Implementation Plan](#14-three-day-implementation-plan)
15. [Five-Minute Demonstration Script](#15-five-minute-demonstration-script)
16. [Measurable Success Criteria](#16-measurable-success-criteria)
17. [Scope, Safety and Security Boundaries](#17-scope-safety-and-security-boundaries)
18. [What Makes NEXUS Different](#18-what-makes-nexus-different)
19. [Hackathon Feasibility Assessment](#19-hackathon-feasibility-assessment)
20. [Notes on the Source Document](#20-notes-on-the-source-document)

---

## 1. The Problem

Hospitals depend on interconnected digital systems for patient records, admissions, pharmacy operations, laboratory investigations, radiology, billing and internal communications. A cyberattack or major IT outage can disrupt several of these at once. The result is not just an IT problem; it becomes a **patient-safety and business-continuity crisis**.

Typical consequences described in the specification:

- Doctors cannot access normal patient records.
- Pharmacy systems cannot retrieve normal medication-order information.
- Laboratory results are delayed.
- Patient admission and discharge systems are affected.
- Diagnostic departments cannot access their normal workflows.
- Hospital administrators lack a unified picture of the operational disruption.

Other affected areas: medication-order verification, patient transfers and handovers, department staffing and resource availability, and hospital-wide operational coordination.

During such incidents, departments report problems through **disconnected channels**. Leadership may not know which systems are unavailable, which departments are affected, which workarounds are active, and which problems remain unresolved.

The US Department of Health and Human Services (HHS) provides dedicated operational-continuity guidance for healthcare cyber incidents (downtime procedures, patient tracking, staffing, pharmacy, laboratory and other critical services).

### Why conventional approaches fall short

Traditional incident dashboards display reported events and system statuses. They do not necessarily understand the **relationships** between hospital systems, departments and operational workflows. For example:

- EHR unavailable → may affect access to patient records.
- ADT unavailable → may affect admission and discharge workflows.
- LIS unavailable → may interrupt laboratory order processing and result reporting.
- Pharmacy systems → may lose access to electronic medication-order information.

A useful coordination system must understand these dependencies while **distinguishing confirmed outages from potential downstream impacts**. It must also recognise that an unavailable digital system does **not** automatically mean the corresponding clinical department has stopped operating. **System status and operational status must be tracked separately.**

---

## 2. The Proposed Solution

NEXUS acts as an **independent AI-powered crisis coordination layer**. It receives operational incident reports, identifies relationships between disruptions, maps dependencies across departments, identifies unresolved continuity issues, and prepares coordinated recommendations for human approval.

It consists of three interconnected capabilities:

| | Capability | Description |
|---|---|---|
| **A** | **Independent Crisis Coordination Infrastructure** | An independently operated environment that lets authorised personnel report operational disruptions without depending on the hospital's primary IT environment. |
| **B** | **Multi-Agent Crisis Intelligence** | Specialised AI agents that interpret incident reports, correlate disruptions, assess operational consequences and prepare continuity recommendations. |
| **C** | **Human-Controlled Operations and Recovery** | A central dashboard where hospital leadership reviews findings, approves recommendations, assigns responsibility and tracks continuity and recovery activities. |

NEXUS **does not replace** hospital incident command, established downtime procedures, clinical judgement or cybersecurity response teams. It is an additional intelligence and coordination layer.

### The critical architectural principle

> NEXUS must not depend on the hospital's primary IT infrastructure to operate.

If the hospital's internal network, EHR, identity provider or communication infrastructure is compromised, NEXUS should remain accessible through an independently managed environment where connectivity permits. If connectivity is lost, it should support a controlled offline reporting and later-synchronisation process. It is designed for **resilience — not immunity** from cyberattacks.

---

## 3. The Hospital Scenario

The specification uses a fictional **350-bed hospital, CityCare Multispecialty Hospital**. At 09:15 AM, employees begin reporting unusual system behaviour and access failures; the hospital suspects a cyber incident. The following reports arrive:

| Time | Department | Reported problem |
|---|---|---|
| 09:15 | Emergency Department | EHR and digital admission workflow unavailable |
| 09:18 | Laboratory | LIS unavailable; test orders and results delayed |
| 09:20 | Pharmacy | Electronic medication-order information inaccessible |
| 09:23 | Administration | Admission and discharge workflows disrupted |
| 09:26 | ICU | Patient monitoring operational, but central EHR access unavailable |
| 09:30 | Radiology | Imaging workflow access interrupted |
| 09:35 | Human Resources | Staffing availability information incomplete |

These look like separate departmental problems but may be connected consequences of one common infrastructure disruption. A shorter example in the document: five reports (EHR unavailable; lab reporting delayed; pharmacy cannot retrieve electronic orders; admission system unavailable; patient-tracking spreadsheet not updated) are recognised not as five independent incidents but as **interconnected consequences of one major IT disruption**. The system generates a consolidated incident report, identifies affected services and recommends invoking approved downtime procedures.

### Questions the Incident Commander needs answered

1. Which systems are actually unavailable?
2. Which departments are affected?
3. Which departments are still operational?
4. Which workflows have been interrupted?
5. Which approved downtime procedures have already been activated?
6. What operational issues remain unresolved?
7. Are there conflicting or incomplete reports?
8. Which departments need additional resources?
9. What decisions require human approval?
10. What must be reconciled after systems are restored?

NEXUS is designed to consolidate this information.

---

## 4. System Architecture

### 4.1 Why independent infrastructure is necessary

If NEXUS were installed inside the hospital network, a ransomware incident that compromises internal servers and the network could take NEXUS down with everything else, defeating its purpose. Simply hosting the application in the cloud is **not** enough: it could still depend on compromised credentials, hospital identity services, hospital internet connectivity, compromised communication channels, or an unavailable AI provider. NEXUS therefore needs a **separate trust boundary**.

### 4.2 Three-layer architecture

**Layer 1 – Hospital Environment** *(existing hospital systems)*
- EHR / EMR
- Hospital Information Management System
- Admission, Discharge and Transfer (ADT) system
- Laboratory Information System (LIS)
- Pharmacy Management System
- Radiology Information System (RIS)
- PACS
- Hospital communication systems

NEXUS does **not** require direct access to these systems for its core crisis-coordination functions.

**Layer 2 – Independent Crisis Coordination Environment** *(hosted and managed independently of the hospital's primary infrastructure)*
- NEXUS web application
- Independent authentication and access control
- Incident-reporting service
- Agent orchestration engine
- Hospital dependency graph
- Incident database
- Human approval workflow
- Audit and feedback records
- Service-health monitoring

**Layer 3 – Independent Reporting and Communication Channels**
Authorised personnel submit reports through approved channels that do not depend on compromised hospital systems:
1. External reporting portal accessed via an independently available device and connection.
2. Upload of approved operational reports.
3. Controlled manual incident entry.
4. Offline incident capture where connectivity is unavailable.

These channels must be separately assessed and approved by the hospital's security team.

```
┌───────────────────────────────────────────────┐
│ Layer 1 – Hospital Environment (may be down)  │
│ EHR · HIMS · ADT · LIS · Pharmacy · RIS · PACS│
│ · Hospital communications                     │
└───────────────────────────────────────────────┘
        ▲ no direct access required for core functions
        │  (humans report what they observe)
┌───────────────────────────────────────────────┐
│ Layer 3 – Independent reporting channels      │
│ portal · report upload · manual entry · offline│
└───────────────────────────────────────────────┘
                      │
                      ▼
┌───────────────────────────────────────────────┐
│ Layer 2 – Independent Crisis Coordination Env.│
│ web app · independent auth · reporting service│
│ · agent orchestration · dependency graph ·    │
│ incident DB · approval workflow · audit/      │
│ feedback · service-health monitoring          │
└───────────────────────────────────────────────┘
```

---

## 5. Three Operating Modes

### Mode 1: Connected Crisis Mode
**Condition:** The hospital's primary IT infrastructure is disrupted, but authorised users can still reach the independent NEXUS environment.

1. Department representatives submit incident reports.
2. NEXUS receives and validates the reports.
3. AI agents analyse the reports.
4. The dependency graph identifies potentially connected disruptions.
5. The platform generates a consolidated operational assessment.
6. The incident commander reviews recommendations.
7. Approved actions are assigned and tracked.

The hospital's EHR can be unavailable while NEXUS remains accessible.

### Mode 2: Offline Continuity Mode
**Condition:** The hospital cannot access the external NEXUS service because internet connectivity or another communication dependency is unavailable.

1. Personnel continue using established hospital downtime procedures.
2. Approved local devices or paper forms capture operational incident reports.
3. Reports are stored locally using an approved secure process.
4. Reports remain queued until an approved independent connection becomes available.
5. Reports are synchronised with NEXUS.
6. AI analysis resumes when the external service is accessible.

> **Important:** cloud-based AI agents are **not** running during the offline period unless a separately designed and secured local inference capability exists. The prototype **simulates** offline capture and later synchronisation rather than attempting to build a fully autonomous offline AI system.

### Mode 3: AI Provider Unavailable
**Condition:** NEXUS itself is accessible, but its external AI provider is unavailable.

1. Incident reports continue to be accepted.
2. Reports are stored in the incident queue.
3. Existing verified information remains accessible.
4. The dashboard displays that AI analysis is temporarily unavailable.
5. New AI assessments remain pending.
6. Processing resumes when the AI provider becomes available.

This prevents an AI API outage from being misrepresented as a complete loss of operational reporting.

---

## 6. Resilience Requirements

| Risk | Proposed protection |
|---|---|
| Hospital network compromised | Independently hosted coordination environment |
| Hospital identity provider unavailable | Separately managed authentication |
| Hospital internet unavailable | Controlled offline capture and later synchronisation |
| AI provider unavailable | Persistent incident queue and delayed analysis |
| External cloud service unavailable | Documented alternate communication and continuity procedures |
| NEXUS credentials compromised | Least-privilege access, strong authentication and access monitoring |
| NEXUS itself attacked | Independent backups, recovery procedures and service monitoring |

These are architectural requirements for a **real deployment**. They must be tested; they should **not** be treated as guarantees.

---

## 7. The Eight AI Agents

NEXUS uses eight specialised agents operating under a **central orchestration layer**.

### Agent 1 — Incident Intelligence Agent
**Responsibility:** Understand incoming incident reports and identify potentially related disruptions.

- **Inputs:** department incident reports; report timestamps; reported system failures; incident descriptions; previous verified incident information.
- **Tasks:** extract affected systems and departments; classify the reported disruption; identify duplicate reports; correlate reports based on timing and shared dependencies; identify contradictory information; assign evidence-based confidence to possible correlations; create a consolidated incident record.
- **Example:** Three departments report access failures within five minutes. The agent identifies a potential common infrastructure disruption and flags it for verification. It **must not** declare ransomware confirmed merely because multiple systems are unavailable.
- **Output:** consolidated incident; related reports; potential common cause; evidence and confidence; missing information requiring verification.

### Agent 2 — Department Impact Assessment Agent
**Responsibility:** Identify which hospital departments and workflows may be affected.

- **Tasks:** map systems to departments; identify direct and indirect dependencies; distinguish confirmed impacts from potential impacts; identify affected operational workflows; highlight departments requiring status confirmation.
- **Example:** EHR unavailable → Emergency Department: patient-record access potentially disrupted; ICU: central patient-record access potentially disrupted; Administration: some admission workflows potentially disrupted; Pharmacy: medication-order information may be affected depending on integration.
- **Constraint:** must not assume every dependent department is completely non-operational.
- **Output:** affected department list; system-to-department dependency map; confirmed and potential impacts; outstanding verification requests.

### Agent 3 — Patient Operations Continuity Agent
**Responsibility:** Identify operational gaps affecting patient-related workflows.

- **Tasks:** track reported admission workflow interruptions; identify incomplete patient handover records; identify transfer coordination gaps; track unresolved patient movement documentation; identify missing operational confirmations.
- **Example:** The Emergency Department reports its digital admission workflow is unavailable. The agent identifies the workflow as disrupted and checks whether the department has confirmed activation of its approved downtime procedure.
- **Constraint:** does **not** make patient-care or patient-transfer decisions.
- **Output:** operational gaps; incomplete documentation indicators; outstanding confirmations; recommended coordination actions.

### Agent 4 — Pharmacy Continuity Agent
**Responsibility:** Monitor pharmacy-related operational disruptions.

- **Tasks:** identify electronic medication-order access problems; track reported pending verification workflows; identify staffing or resource shortages; check whether approved pharmacy downtime procedures have been activated; identify unresolved operational dependencies.
- **Example:** Pharmacy reports electronic orders cannot be retrieved. The agent asks whether the approved manual verification process is active. If the Pharmacy Manager confirms it is, the platform records that correction and updates the outstanding issue to the actual unresolved problem.
- **Constraint:** must **not** prescribe, approve, modify or recommend medication for individual patients.

### Agent 5 — Laboratory and Diagnostic Coordination Agent
**Responsibility:** Track laboratory and diagnostic workflow disruptions.

- **Tasks:** identify LIS and diagnostic system interruptions; track reported pending test processing; track delayed report communication; identify missing acknowledgement of critical-result communications; highlight unresolved department coordination issues.
- **Example:** The laboratory reports the LIS is unavailable and result reporting is delayed. The agent identifies the affected workflow and flags the need for the laboratory to confirm its approved downtime process and communication arrangements.
- **Constraint:** does **not** interpret test results or make diagnostic decisions.

### Agent 6 — Resource Coordination Agent
**Responsibility:** Identify operational resource constraints.

- **Tasks:** review reported staffing availability; identify departments reporting shortages; track availability of approved paper forms; identify printer and workstation requirements; identify alternative communication resources; track requests for additional operational support.
- **Example:** Several departments require additional staff for manual documentation. The agent consolidates those requests and identifies resource conflicts for the incident commander.
- **Constraint:** does **not** autonomously assign clinical staff or change staffing schedules.

### Agent 7 — Crisis Reasoning and Recovery Coordinator
**Responsibility:** Consolidate findings and prepare the overall crisis assessment. This is the **central reasoning agent**.

It receives information from the other agents and evaluates: what has actually happened; which disruptions may be related; what is confirmed; what remains uncertain; which operational workflows are affected; which approved downtime procedures are active; which departments must provide additional information; which issues require human decisions; and what must be reconciled after restoration. It also **identifies contradictions between agents**.

**Example:** The Department Impact Agent reports pharmacy operations potentially affected; the Pharmacy Continuity Agent reports the approved manual process is already active; the Resource Coordination Agent reports a staffing shortage. The coordinator should **not** repeat a generic recommendation to activate manual pharmacy procedures. Instead it reports:

- **Verified status:** Manual pharmacy downtime procedure active.
- **Outstanding issue:** Additional staffing required to support manual processing.
- **Recommended coordination action:** Escalate the staffing requirement to the hospital incident commander.

All recommendations require human review and approval.

### Agent 8 — Resilience and Communication Agent
**Responsibility:** Monitor the availability of NEXUS's own operating environment and reporting channels.

- **Tasks:** monitor external service availability; track reporting-channel availability; identify queued incident reports; track synchronisation status; identify failed submissions; flag unavailable AI services; verify that received reports are complete and consistent; monitor offline-to-online recovery status.
- **Example:** The hospital loses internet connectivity. The agent cannot continue cloud-based processing during the outage, but the platform's resilience layer retains the status of queued reports and shows synchronisation is pending when the service becomes accessible again.
- **Important distinction:** this agent **monitors** resilience. The actual resilience comes from independent infrastructure, security controls, offline capture and tested recovery procedures.

---

## 8. Hospital Dependency Intelligence Graph

A major differentiating feature. A conventional dashboard displays system failures; NEXUS should understand how those failures may affect hospital operations.

### 8.1 What the graph represents

- **Nodes:** hospital systems; departments; operational workflows; reporting channels; resources.
- **Relationships:** depends on; provides information to; supports workflow; used by department; requires confirmation from; potentially affects.

**Examples**
```
EHR            → Patient Record Access   → Emergency Department
EHR            → Patient Record Access   → ICU
ADT            → Admission Workflow      → Emergency Department
LIS            → Laboratory Processing   → Central Laboratory
Pharmacy System→ Electronic Order Access → Pharmacy
```

### 8.2 How the graph is used

When an incident report arrives, the system identifies the affected node and examines connected dependencies. For *"EHR unavailable"*, the graph identifies patient-record access as **directly affected**; ICU and Emergency Department workflows as **potentially affected**; and pharmacy and laboratory integrations as **requiring verification**.

The platform must distinguish four categories:
1. Confirmed outage.
2. Reported operational impact.
3. Potential downstream impact.
4. Unverified dependency.

This prevents the AI from treating every connected system as unavailable.

### 8.3 Technology
For the hackathon: **NetworkX** for the graph, graph definitions stored as **JSON**, and a graph visualisation library for relationships. Neo4j may be considered for a fuller implementation but is not essential for the initial prototype.

---

## 9. Dashboard Modules

The main user is the Hospital Emergency Operations Coordinator. The dashboard must support rapid scanning and operational decision-making.

### Module A — Hospital Situation Overview
Displays: current incident status; number of affected departments; number of unavailable systems; number of unresolved operational issues; number of pending reports; recommendations awaiting approval; NEXUS service health; current operating mode.

The **operating-mode indicator** shows one of: *Connected Crisis Mode*, *Offline Continuity Mode*, *AI Provider Unavailable*. The interface must make clear whether the platform is receiving live reports, storing reports for later synchronisation, or temporarily unable to perform AI analysis.

### Module B — Incident Correlation Centre
Displays: incoming reports; related incidents; potential common disruptions; affected systems; report timestamps; confidence and supporting evidence; conflicting information; reports awaiting verification.

### Module C — Department Operations Board
Displays each department separately, with **System Status** and **Operational Status** kept distinct:

| Department | System Status | Operational Status | Outstanding Issue |
|---|---|---|---|
| Emergency | EHR unavailable | Downtime procedure active | Admission reconciliation |
| Pharmacy | Electronic orders unavailable | Manual process active | Staffing shortage |
| Laboratory | LIS unavailable | Limited manual operation | Delayed reporting |
| ICU | EHR unavailable | Monitoring operational | Record access |
| Administration | ADT unavailable | Manual documentation | Patient movement records |

The dashboard must **never equate a system outage with a department shutdown.**

### Module D — AI Crisis Assessment
Shows the consolidated assessment: suspected incident pattern; systems affected; departments affected; connected dependencies; confirmed impacts; potential impacts; contradictory reports; missing information; operational bottlenecks; evidence-based confidence. Every important conclusion should be **traceable** to the reports or verified information that support it.

### Module E — Action and Human Approval Centre
Every recommendation carries: recommendation; reason; supporting evidence; responsible department; priority; approval status; assigned owner; progress status; timestamp.

Possible statuses: **Awaiting Approval · Approved · Rejected · In Progress · Completed · Blocked.**

No operational recommendation may be presented as an executed action unless a human has approved it **and** the relevant team has confirmed its execution.

### Module F — Recovery and Audit Centre
When systems return, hospitals must reconcile work done during downtime. Tracks: patient movement documentation; admission and discharge records; pharmacy downtime records; laboratory orders and results; outstanding handovers; pending operational tasks; department-level restoration confirmations. The platform maintains a **reconciliation checklist**.

IT/security teams remain responsible for system restoration and security validation. NEXUS must **not** independently declare compromised systems safe to reconnect.

---

## 10. Human Approval and Feedback

### Human approval
All operational recommendations require human review. The incident commander **approves, rejects, or requests additional information**; approved actions are assigned to responsible departments and tracked (see Module E and workflow Steps 7–8).

### Human feedback and continuous improvement
The system should improve its next assessment using **verified human corrections**, because an AI system can misunderstand a department's operational situation.

**Worked example**
- Initial AI finding: *Pharmacy downtime procedures may need activation.*
- Human correction: The Pharmacy Manager confirms the approved manual process is already active; the real issue is insufficient staffing.

| Field | Value |
|---|---|
| Original finding | Pharmacy downtime procedure may need activation |
| Human correction | Manual procedure already active |
| Verified status | Manual procedure active |
| Remaining issue | Staffing shortage |
| Reviewer | Pharmacy Manager |
| Timestamp | Recorded |
| Decision | Previous recommendation updated |

When the next assessment runs, the system retrieves the verified correction and avoids repeating the incorrect recommendation.

> **Implementation detail:** the prototype uses **persistent feedback storage and retrieval**. It must **not** claim the underlying AI model has been retrained. The improvement comes from using verified operational context in subsequent assessments.

---

## 11. End-to-End Workflow

1. **Incident Reporting** — An authorised department representative submits an incident report.
2. **Report Validation** — The platform checks completeness, source, timestamp and reporting status.
3. **Incident Intelligence** — The Incident Intelligence Agent extracts relevant information and identifies related reports.
4. **Dependency Analysis** — The Department Impact Agent and dependency graph identify potentially affected systems, departments and workflows.
5. **Specialised Assessment** — The Patient Operations, Pharmacy, Laboratory and Resource agents analyse their respective areas.
6. **Crisis Reasoning** — The Crisis Reasoning and Recovery Coordinator consolidates findings, identifies contradictions and produces a coordinated assessment.
7. **Human Review** — The incident commander approves, rejects or requests additional information.
8. **Action Tracking** — Approved actions are assigned to responsible departments and tracked.
9. **Feedback** — Human corrections are stored as verified operational context.
10. **Recovery** — When systems are restored and validated by the appropriate teams, NEXUS supports reconciliation of work completed during downtime.
11. **Post-Incident Review** — The platform generates a timeline, unresolved issues, decisions, corrections and recovery summary.

---

## 12. Technology Stack

Deliberately lightweight for a short hackathon prototype.

| Component | Suggested technology | Purpose |
|---|---|---|
| Frontend | Streamlit | Operational dashboard |
| Backend | Python | Application logic |
| API | FastAPI | Reporting and application endpoints |
| Agent orchestration | LangGraph or custom Python orchestration | Coordinate specialised agents |
| LLM | Gemini or another available provider | Incident interpretation and reasoning |
| Dependency graph | NetworkX | Hospital dependency intelligence |
| Database | SQLite | Incidents, actions and feedback |
| Visualisation | Plotly / graph visualisation library | Incident and dependency views |
| Data format | JSON / CSV | Synthetic hospital data |

The prototype uses a **local development environment with synthetic data**. A production architecture would require a separately operated and secured deployment environment.

---

## 13. Data Model and Sample Dataset

The fictional hospital dataset is created **before** implementing the agents. **Fictional information only — no real patient records.**

- **A. Hospital Departments:** Emergency Department, ICU, Pharmacy, Laboratory, Radiology, Administration, Human Resources, Hospital IT.
- **B. Hospital Systems:** EHR, ADT, LIS, Pharmacy Management System, RIS, PACS, Hospital Communication System.
- **C. Incident Reports** — each has: Incident ID; reporting department; affected system; timestamp; description; severity; report source; verification status; operational impact; current workaround; additional information required.
- **D. Department Status** — each has: department name; system availability; operational status; downtime procedure status; resource constraints; outstanding issues.
- **E. Dependency Graph:** system-to-department and system-to-workflow relationships.
- **F. Human Feedback:** original AI finding; human correction; verified status; reviewer role; timestamp; updated action.
- **G. Platform Resilience State:** current operating mode; external service status; AI provider status; reporting-channel status; queued report count; last successful synchronisation.

---

## 14. Three-Day Implementation Plan

The objective is **not** a production hospital cyber-resilience system in three days; it is to demonstrate the core value through a working, controlled prototype.

### Day 1 — Foundation and Resilience
**Goal:** Build the reporting foundation and show NEXUS is architecturally independent of the simulated hospital environment.

Tasks: set up project structure; create fictional hospital data; define departments, systems and dependencies; create incident-reporting interface; implement incident storage; create the hospital dependency graph; implement the three operating modes; build the initial dashboard; add service-health and reporting-channel indicators.

**Deliverable:** A user can submit an incident, see it recorded and view the hospital's current operational status. The dashboard can switch between Connected, Hospital Internet Down and AI Provider Unavailable.

### Day 2 — Multi-Agent Intelligence
**Goal:** Show NEXUS can interpret fragmented reports and produce a coordinated assessment.

Tasks: implement all eight agents (Incident Intelligence, Department Impact Assessment, Patient Operations Continuity, Pharmacy Continuity, Laboratory and Diagnostic Coordination, Resource Coordination, Crisis Reasoning and Recovery Coordinator, Resilience and Communication); connect agents through the orchestration layer; integrate the dependency graph into the assessment; add evidence and confidence to important findings.

**Deliverable:** Multiple incident reports can be processed into a consolidated crisis assessment with affected departments, dependencies, missing information and recommended actions.

### Day 3 — Human Approval, Feedback and Demo
**Goal:** Turn the intelligence engine into a complete operational demonstration.

Tasks: implement human approval and rejection; add assignment and action tracking; implement persistent feedback storage; demonstrate a human correction changing the next assessment; implement offline report queueing; demonstrate synchronisation after connectivity returns; demonstrate AI provider unavailability; add audit timeline; improve dashboard presentation; test the complete five-minute demonstration.

**Deliverable:** A working end-to-end demonstration covering incident reporting, agent analysis, human approval, resilience and recovery coordination.

---

## 15. Five-Minute Demonstration Script

One continuous story.

| Scene | Time | Content |
|---|---|---|
| **1 – The Crisis** | 0:00–0:45 | Introduce CityCare Multispecialty Hospital. Trigger a simulated cyber-related infrastructure disruption. Show EHR, LIS, pharmacy electronic-order access and ADT unavailable. Submit reports from affected departments; explain they are initially fragmented. |
| **2 – AI Incident Intelligence** | 0:45–1:45 | Run the agent assessment. Show reports correlated into a potential common disruption, affected systems and departments, the dependency graph, confirmed vs potential impacts, and missing information. Explain the system does not assume every connected department has stopped operating. |
| **3 – Operational Coordination** | 1:45–2:45 | Show the Department Operations Board: pharmacy manual process already active; laboratory reporting delayed; ICU monitoring still operational; emergency admission documentation requiring reconciliation. Show consolidated recommendations. |
| **4 – Human Feedback** | 2:45–3:30 | The Pharmacy Manager corrects the AI's initial finding; the system records that the manual pharmacy process is already active and the remaining problem is staffing. Re-run the assessment and show the new recommendation reflects the verified correction. |
| **5 – The Critical Resilience Test** | 3:30–4:30 | Switch to **Hospital Internet Down**: cloud AI analysis unavailable, offline capture active, reports queued. Restore independent connectivity and show reports synchronising. Optionally switch to **AI Provider Unavailable** and show reports still accepted and queued for analysis. |
| **6 – Recovery and Closing** | 4:30–5:00 | Show incident timeline, approved actions, outstanding issues, department restoration confirmations, recovery reconciliation checklist. |

**Closing statement:**
> "NEXUS does not replace a hospital's clinical teams or cybersecurity response team. It provides an independent intelligence and coordination layer that helps hospital leadership understand operational disruption, coordinate continuity measures and maintain visibility when primary digital infrastructure becomes unavailable."

---

## 16. Measurable Success Criteria

The prototype should demonstrate measurable improvement rather than just displaying AI-generated text, using the **same synthetic incident scenario** for baseline and prototype.

| Measurement | Manual baseline | Prototype target |
|---|---|---|
| Consolidating multiple incident reports | 20 minutes | 10 minutes |
| Identifying potentially affected departments | 15 minutes | 5 minutes |
| Preparing an initial operational assessment | 20 minutes | 8 minutes |
| Identifying contradictory reports | Manual review | Automatically flagged |
| Recording and reusing human corrections | Manual tracking | Persisted and retrieved |
| Reporting during simulated connectivity loss | No central reporting | Offline capture and later synchronisation |

These are **proposed prototype targets, not validated hospital-industry benchmarks.** Actual performance should be measured during the demonstration.

---

## 17. Scope, Safety and Security Boundaries

This is a healthcare project; its limitations must be explicit.

### What NEXUS can do
- Accept operational incident reports.
- Correlate potentially related disruptions.
- Identify hospital system dependencies.
- Assess departmental operational impacts.
- Identify missing information.
- Track continuity actions.
- Prepare recommendations for human approval.
- Maintain an audit trail.
- Support recovery reconciliation.
- Queue reports during connectivity loss.

### What NEXUS must not do
- Diagnose patients.
- Recommend or prescribe medication.
- Approve medication orders.
- Make clinical treatment decisions.
- Autonomously transfer patients.
- Modify patient records.
- Shut down hospital systems.
- Isolate hospital networks.
- Remove malware.
- Restore compromised infrastructure.
- Declare a compromised system safe to reconnect.
- Replace the hospital's incident commander or clinical leadership.

The system also must not handle real malware or perform security remediation automatically.

### Responsibilities remain with humans
- IT and cybersecurity teams: technical incident response and restoration.
- Clinical teams: patient-care decisions.
- All operational recommendations remain subject to human approval.

### Scope warning
A complete production-grade system is far beyond a three-day hackathon. The deliverable demonstrates the core concept with **synthetic data and simulated failure modes**, and must **not** claim to provide production-grade hospital cybersecurity, clinical continuity or disaster recovery. The prototype also does not claim to retrain the AI model, and offline AI inference is simulated rather than built.

---

## 18. What Makes NEXUS Different

The differentiation is not simply that it uses eight AI agents. It combines four capabilities:

1. **Cross-Department Incident Intelligence** — connects reports from different departments to identify potentially related disruptions.
2. **Hospital Dependency Intelligence** — understands relationships between systems, departments and workflows.
3. **Human-Governed Operational Coordination** — turns fragmented information into traceable recommendations, approval workflows and assigned actions.
4. **Independent Crisis Coordination** — remains separate from the hospital's primary IT infrastructure and supports offline capture when external connectivity is unavailable.

Together these make NEXUS more than an incident-reporting dashboard: an operational crisis intelligence and coordination platform.

**Central idea:** A hospital should not lose its ability to coordinate a crisis simply because its primary digital systems are unavailable.

---

## 19. Hackathon Feasibility Assessment

| One-week fit criterion | Assessment |
|---|---|
| One named user | Pass — Hospital Emergency Operations Coordinator |
| Feedback loop | Pass — verified corrections influence subsequent assessments |
| Sample data available on Day 1 | Pass — entirely synthetic hospital and incident dataset |
| AI step that rules/reports cannot adequately solve | Pass, if the prototype demonstrates evidence-based incident correlation, dependency reasoning and conflict resolution |
| Measurable before-and-after result | Pass — report consolidation and assessment time can be measured |
| End-to-end five-minute demo | Pass — connected, offline, AI-provider-outage and human-feedback scenarios |

The source document rates three-day feasibility as **very high** and notes the project makes an impressive demonstration because it combines IT, healthcare operations, patient safety and crisis management.

---

## 20. Notes on the Source Document

Points where the PDF is internally inconsistent or loosely worded, recorded so they can be resolved deliberately rather than silently:

1. **Agent count.** The first page's introductory table lists seven agents under the earlier name "CrisisCommand" (Incident Intelligence, Department Impact, Patient Operations, Pharmacy Continuity, Laboratory Coordination, Resource, Recovery Coordinator). The detailed specification (Section 5) defines **eight**, adding the Resilience and Communication Agent and naming the coordinator "Crisis Reasoning and Recovery Coordinator". This document follows the eight-agent specification.
2. **Mode naming.** Section 4.3 calls the second mode "Offline Continuity Mode"; the Day 1 plan and demo script call the equivalent switch "Hospital Internet Down". They refer to the same simulated condition.
3. **Project name.** The first page says "What CrisisCommand becomes — NEXUS"; the project name throughout is **NEXUS**.
4. **Unspecified details.** The PDF does not specify the choice of LLM provider (Gemini "or another"), the choice between LangGraph and custom orchestration, or the specific graph-visualisation library; these are left open.
