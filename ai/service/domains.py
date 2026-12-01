"""Which departments feed which specialist (routing scope), and how catalogs refine it.

ASSUMPTION (documented, not a backend contract): the department IDs come from
``API_CONTRACT.md`` (``DEPT-ED, DEPT-ICU, DEPT-PHARM, DEPT-LAB, DEPT-RAD, DEPT-ADMIN,
DEPT-HR, DEPT-IT``). The domain each one belongs to is NEXUS's own mapping from the guide
(Pharmacy -> pharmacy; Laboratory and Radiology -> laboratory/diagnostic; HR -> staffing
resources; ED and Admin -> admissions/discharge). Keyword routing still applies to every
other department, so this only ADDS reports to a specialist, never removes them.

When the backend catalog is loaded, scopes are intersected with it so an ID the backend
does not know is never used.
"""

from __future__ import annotations

from collections.abc import Collection

from ..agents.specialist import DomainScope
from ..schemas import SpecialistDomain

DEFAULT_DEPARTMENT_SCOPE: dict[SpecialistDomain, frozenset[str]] = {
    SpecialistDomain.PATIENT_OPERATIONS: frozenset({"DEPT-ED", "DEPT-ADMIN"}),
    SpecialistDomain.PHARMACY: frozenset({"DEPT-PHARM"}),
    SpecialistDomain.LABORATORY: frozenset({"DEPT-LAB", "DEPT-RAD"}),
    SpecialistDomain.RESOURCE: frozenset({"DEPT-HR"}),
}


def build_scopes(
    known_departments: Collection[str] | None = None,
) -> dict[SpecialistDomain, DomainScope]:
    """Specialist routing scopes, limited to departments the backend catalog knows (if loaded)."""
    scopes: dict[SpecialistDomain, DomainScope] = {}
    for domain, departments in DEFAULT_DEPARTMENT_SCOPE.items():
        allowed = departments if not known_departments else departments & set(known_departments)
        scopes[domain] = DomainScope(department_ids=frozenset(allowed))
    return scopes
