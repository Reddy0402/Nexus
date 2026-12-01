"""NEXUS agents.

Implemented:
  Phase 2: Incident Intelligence, Department Impact Assessment.
  Phase 3A: Patient Operations Continuity, Pharmacy Continuity,
            Laboratory and Diagnostic Coordination, Resource Coordination.

  Phase 4: Crisis Coordinator (Agent 7), Resilience and Communication (Agent 8).
"""

from .coordinator import CrisisCoordinatorAgent
from .department_impact import DepartmentImpactAgent
from .incident_intelligence import IncidentIntelligenceAgent, KnownEntityIds
from .laboratory_coordination import LaboratoryCoordinationAgent
from .patient_operations import PatientOperationsAgent
from .pharmacy_continuity import PharmacyContinuityAgent
from .resilience import ResilienceAgent
from .resource_coordination import ResourceCoordinationAgent
from .specialist import DomainScope, to_state_update

__all__ = [
    "CrisisCoordinatorAgent",
    "DepartmentImpactAgent",
    "DomainScope",
    "IncidentIntelligenceAgent",
    "KnownEntityIds",
    "LaboratoryCoordinationAgent",
    "PatientOperationsAgent",
    "PharmacyContinuityAgent",
    "ResilienceAgent",
    "ResourceCoordinationAgent",
    "to_state_update",
]
