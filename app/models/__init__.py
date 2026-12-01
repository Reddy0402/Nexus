"""Models package for NEXUS backend. Importing it registers every table."""

from app.models.action import Action  # noqa: F401
from app.models.agent_finding import AgentFinding  # noqa: F401
from app.models.assessment import Assessment  # noqa: F401
from app.models.audit_event import AuditEvent  # noqa: F401
from app.models.consolidated_incident import ConsolidatedIncident  # noqa: F401
from app.models.department import Department  # noqa: F401
from app.models.dependency_edge import DependencyEdge  # noqa: F401
from app.models.hospital_system import HospitalSystem  # noqa: F401
from app.models.id_counter import IdCounter  # noqa: F401
from app.models.human_feedback import HumanFeedback  # noqa: F401
from app.models.incident_report import IncidentReport  # noqa: F401
from app.models.platform_state import PlatformState  # noqa: F401
from app.models.recommendation import Recommendation  # noqa: F401
from app.models.resource import Resource  # noqa: F401
from app.models.sync_queue import SyncQueue  # noqa: F401
from app.models.workflow import Workflow  # noqa: F401
