"""Submit a face-based gear attachment through the development live assembly edit."""

from dataclasses import replace
from typing import Mapping, Optional

from ..gears import base
from ..store import same_path
from ..workbook import layout
from . import locators
from .assembly_plan import frame_data
from .assembly_service import (
    ENTRY_EDIT, ENTRY_READ, LIBRARY, AssemblyLanding, AssemblyRecord, AssemblyRequest, AssemblyServiceError,
    check_record, described_document, edit_route,
)
from .attach import AttachPlan
from .locator_read import LocatorRead, recheck_locator
from .model import SCHEMA, check_request_key
from .serialise import op_to_data


def attach_request(plan: AttachPlan, part_path: str, record: AssemblyRecord, described,
                   read: LocatorRead, request_key: str, *, extension: str,
                   phase_handle: str = "", observed: Optional[AssemblyLanding] = None) -> AssemblyRequest:
    """Build the write from a fresh locator read, leaving every existing occurrence protected."""
    check_record(record)
    check_request_key(request_key)
    document = described_document(described, record.document.document_ref)
    if not read.configuration or read.document_ref != document.document_ref:
        raise AssemblyServiceError("The locator recheck must identify the target assembly and its configuration.")
    if (document.path and not same_path(read.path, document.path)) or (
        not document.path and (read.path or read.title != document.title)
    ):
        raise AssemblyServiceError("The locator recheck and document description identify different open assemblies.")
    state = described.get("document", described)
    if isinstance(state, Mapping) and state.get("configuration", read.configuration) != read.configuration:
        raise AssemblyServiceError("The assembly configuration changed since the locator recheck.")
    if plan.params != {"preserveExisting": True, "mayChange": []}:
        raise AssemblyServiceError("A face attach protects all existing components. Attaching and meshing in a single change is unavailable.")
    if any(row.handle == plan.handle or row.gear == plan.gear for row in record.components):
        raise AssemblyServiceError(f"Gear {plan.gear} or its component handle is already recorded in this assembly.")
    for locator in plan.locators:
        status = recheck_locator(locator, read, allow_equivalent_component=True)
        if status.state != locators.CURRENT or not status.face_checked:
            raise AssemblyServiceError(status.sentence or f"The geometry of locator {locator.id} was not checked.")
    route = replace(edit_route(document.document_ref, [part_path], plan.params, extension=extension,
                               summary=[f"Attach gear {plan.gear} by the cylinder and planar face."]),
                    active_configuration=read.configuration)
    ops = [
        base.AddComponent(plan.handle, route.targets[1], plan.frame.at),
        base.Unfix(plan.handle),
        base.Place(plan.handle, plan.frame.rotation, plan.frame.at),
        *(base.Mate(m.id, m.kind, m.a, m.b, m.value_mm) for m in plan.mates),
        base.Rebuild(),
    ]
    job = {
        "schema": SCHEMA, "job": ENTRY_EDIT, "requestKey": request_key, "library": LIBRARY,
        "plan": {"kind": layout.ASSEMBLY_KIND, "recipe": "attach", "ops": [op_to_data(op) for op in ops]},
        "components": {}, "senses": {}, "frames": {plan.handle: frame_data(plan.frame)},
        "locators": [locators.job_locator(locator) for locator in plan.locators],
    }
    if phase_handle:
        partner = record.component(phase_handle)
        if (partner is None or not partner.identity or partner.unresolved or observed is None or not observed.ok
                or observed.kind != ENTRY_READ or observed.record is None or observed.result is None
                or observed.record.document.document_ref != document.document_ref
                or observed.record.component(phase_handle) != partner
                or observed.result.read.get("configuration") != read.configuration
                or phase_handle not in observed.frames):
            raise AssemblyServiceError("The phase partner must have a fresh frame and an exact occurrence identity "
                                       "in the attachment configuration.")
        job["components"][phase_handle] = {"name": partner.name, "path": partner.path, "identity": partner.identity}
        job["frames"][phase_handle] = frame_data(observed.frames[phase_handle])
    current_record = replace(record, document=replace(record.document, title=document.title, path=document.path))
    request = AssemblyRequest(ENTRY_EDIT, request_key, job, route, document, ((plan.handle, route.targets[1]),),
                              {plan.handle: plan.gear}, plan.params, current_record, notes=plan.unproven)
    request.input()
    return request
