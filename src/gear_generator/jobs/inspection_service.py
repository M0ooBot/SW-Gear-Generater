"""Route and land M4 inspections through the SolidWorks development bundle."""

from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional, Tuple

from . import assembly_service as assembly
from . import inspection as ins
from .assembly_plan import TurnTest
from .result import LAYER_CLEAN, LAYER_SW_AGENT, JobResult, ResultError
from .service import ExtensionRoute, ServiceResult
from .transport import TransportError


@dataclass(frozen=True)
class InspectionServiceRequest:
    record: assembly.AssemblyRecord
    document: assembly.AssemblyDocument
    inspection: ins.InspectionRequest
    route: ExtensionRoute

    @property
    def kind(self) -> str:
        return self.inspection.job

    @property
    def request_key(self) -> str:
        return self.inspection.request_key

    @property
    def job(self) -> dict:
        return self.inspection.to_data()

    def input(self) -> dict:
        return self.route.input(self.job)


def build_request(record: assembly.AssemblyRecord, described: Any, request_key: str, *, extension: str,
                  interference: Optional[ins.InterferenceRequest] = None, turn: Optional[TurnTest] = None,
                  observed: Optional[assembly.AssemblyLanding] = None, purpose: Optional[str] = None,
                  timeout_minutes: Optional[int] = None) -> InspectionServiceRequest:
    """Send the check as a live edit of the recorded document, with the whole change under no net change."""
    assembly.check_extension(extension)
    assembly.check_record(record)
    document = assembly.described_document(described, record.document.document_ref)
    if not document.configuration or not document.configuration.strip():
        raise ins.InspectionError("SW-Agent did not describe a readable active assembly configuration.")
    targets = ins.target_handles(interference, turn)
    assembly.check_ownership(record, targets, (), observed)
    if observed is not None and (observed.result is None or
                                 observed.result.read.get("configuration") != document.configuration):
        raise ins.InspectionError("The assembly read did not observe the active configuration SW-Agent described.")
    components = []
    for row in record.components:
        identity = None if row.unresolved else row.identity
        if row.handle in targets:
            if not identity:
                raise ins.InspectionError(f"{row.handle} has no resolved SW-Agent identity in the box's record.")
            if not row.path:
                raise ins.InspectionError(f"{row.handle} has no recorded part file for the inspection to verify.")
        components.append(ins.BoxComponent(row.handle, identity, row.name, row.gear, row.path))
    inspection = ins.inspection_request(request_key, document.document_ref, components,
                                        interference=interference, turn=turn)
    action = ("Check interference and turn the gear train." if interference is not None and turn is not None
              else "Turn the gear train and put it back." if turn is not None else "Check for interference.")
    route = ExtensionRoute(
        entry=inspection.job, extension=extension, effects="edits-open-document", new_document=None,
        targets=(document.document_ref,), write_contract="agent-v1", recovery_policy=assembly.RECOVERY,
        active_configuration=document.configuration,
        purpose=purpose or action, timeout_minutes=timeout_minutes, params=inspection.params(),
        summary=(action, "The inspection restores the assembly and its selection. SolidWorks may mark it modified.",
                 "No file is saved."),
    )
    request = InspectionServiceRequest(record, document, inspection, route)
    request.input()
    return request


@dataclass(frozen=True)
class InspectionLanding:
    layer: str
    change_id: Optional[str]
    verdict: Optional[ins.InspectionVerdict] = None
    no_net_change: Optional[ins.NoNetChange] = None
    failed_change: Optional[ins.FailedChange] = None
    problems: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    selection_restored: Optional[bool] = None
    save_flag_set: Optional[bool] = None
    dirty_components: Optional[Tuple[str, ...]] = None
    unprotected_components: Optional[Tuple[str, ...]] = None
    equations_restored: Optional[bool] = None

    @property
    def ok(self) -> bool:
        return (self.layer == LAYER_CLEAN and self.verdict is not None and self.verdict.ok
                and self.no_net_change is not None and not self.problems)

    def lines(self) -> list:
        lines = self.verdict.lines() if self.verdict is not None else []
        lines.extend(f"CHECK   {problem}" for problem in self.problems)
        lines.extend(f"note    {note}" for note in self.notes)
        return lines


def land(request: InspectionServiceRequest, answer: ServiceResult) -> InspectionLanding:
    """Land the settled job. Readings are usable only after its document and no-net-change receipt are verified."""
    if answer.pending:
        raise ins.InspectionError(f"Job {answer.job_id} has not finished. Poll it for the inspection result.")
    if answer.request_key and answer.request_key != request.request_key:
        return InspectionLanding(LAYER_SW_AGENT, answer.change_id,
                                 problems=("SW-Agent's reply is for a different request.",))
    if answer.outcome is None:
        why = answer.error_message or "SW-Agent returned no inspection outcome."
        return InspectionLanding(LAYER_SW_AGENT, answer.change_id, problems=(why,))
    if not answer.done:
        return InspectionLanding(LAYER_SW_AGENT, answer.change_id,
                                 problems=("SW-Agent's reply does not mark the inspection complete.",))
    try:
        outcome = answer.landed(request_key=request.request_key, job=request.kind)
    except (ResultError, TransportError) as exc:
        return _failed(request, answer.change_id, LAYER_SW_AGENT, answer.outcome, str(exc),
                       ran=answer.act_dispatched is not False)

    receipt = outcome.outcome
    change_id = outcome.change_id or answer.change_id
    if not outcome.ok:
        return _failed(request, change_id, outcome.layer, receipt, outcome.sentence(), ran=outcome.ran,
                       result=outcome.result)
    if not answer.ok:
        return InspectionLanding(LAYER_SW_AGENT, change_id,
                                 problems=("SW-Agent's reply reports a failure alongside a successful outcome.",))
    if outcome.change_outcome and outcome.change_outcome != "success":
        return _failed(request, change_id, LAYER_SW_AGENT, receipt,
                       f"SW-Agent recorded the inspection change as {outcome.change_outcome}.", ran=True,
                       result=outcome.result)

    document = receipt.get("document")
    if not isinstance(document, Mapping) or document.get("documentRef") != request.document.document_ref:
        return InspectionLanding(LAYER_CLEAN, change_id,
                                 problems=("SW-Agent's receipt does not identify the requested assembly.",))
    if document.get("configuration") != request.document.configuration:
        return InspectionLanding(LAYER_CLEAN, change_id,
                                 problems=("SW-Agent's receipt does not identify the requested assembly configuration.",))
    evidence = _restoration(request, receipt, outcome.result)
    try:
        change = ins.judge_no_net_change(request.inspection, receipt)
    except ins.InspectionError as exc:
        return InspectionLanding(LAYER_CLEAN, change_id, problems=(str(exc),), **evidence)
    if change.problems:
        return InspectionLanding(LAYER_CLEAN, change_id, no_net_change=change,
                                 problems=change.problems, notes=change.notes, **evidence)

    try:
        reading = ins.reading_from_result(outcome.result, request.inspection)
        created = outcome.result.created
        if created.documents or created.components or created.mates:
            raise ins.InspectionError("The worker reported creations left behind by the inspection.")
        if reading.selection is None or reading.selection.restored is not True:
            raise ins.InspectionError("The worker did not confirm that it restored the assembly's selection.")
        names, name_notes = ins.names_from_receipt(request.inspection, receipt) if request.inspection.interference \
            else ({}, [])
        verdict = ins.judge_inspection(request.inspection, reading, names)
    except ins.InspectionError as exc:
        return InspectionLanding(LAYER_CLEAN, change_id, no_net_change=change,
                                 problems=(str(exc),), notes=change.notes, **evidence)
    return InspectionLanding(LAYER_CLEAN, change_id, verdict, change, notes=change.notes + tuple(name_notes),
                             **evidence)


def _restoration(request: InspectionServiceRequest, receipt: Mapping[str, Any],
                 result: Optional[JobResult]) -> dict:
    """Independently reported state. Missing fields do not establish restoration."""
    evidence = {}
    if (result is not None and result.request_key == request.request_key and result.job == request.kind
            and result.document.document_ref in ("", request.document.document_ref)
            and "inspection" not in result.read_errors):
        reading = result.read.get("inspection")
        if isinstance(reading, Mapping) and type(reading.get("schema")) is int and reading["schema"] == ins.INSPECTION_SCHEMA:
            try:
                selection = ins.selection_from_data(reading.get("selection"))
            except ins.InspectionError:
                selection = None
            if selection is not None:
                evidence["selection_restored"] = selection.restored
    if isinstance(receipt.get("saveFlagSet"), bool):
        evidence["save_flag_set"] = receipt["saveFlagSet"]
    for key, field in (("dirtyComponents", "dirty_components"), ("unprotected", "unprotected_components")):
        names = receipt.get(key)
        if isinstance(names, list) and all(isinstance(name, str) for name in names):
            evidence[field] = tuple(names)
    changed = receipt.get("changed")
    if isinstance(changed, Mapping) and isinstance(changed.get("equations"), bool):
        evidence["equations_restored"] = not changed["equations"]
    return evidence


def _failed(request: InspectionServiceRequest, change_id: Optional[str], layer: str,
            receipt: Mapping[str, Any], why: str, *, ran: bool,
            result: Optional[JobResult] = None) -> InspectionLanding:
    if not ran:
        return InspectionLanding(layer, change_id, problems=(why,))
    document = receipt.get("document")
    if isinstance(document, Mapping) and (
            document.get("documentRef", request.document.document_ref) != request.document.document_ref or
            document.get("configuration", request.document.configuration) != request.document.configuration):
        return InspectionLanding(layer, change_id,
                                 problems=(why, "The failure report identifies a different assembly or configuration."))
    findings = receipt.get("findings", [])
    evidence = _restoration(request, receipt, result)
    try:
        failed = ins.judge_failed_change(request.inspection, findings, why)
    except ins.InspectionError as exc:
        return InspectionLanding(layer, change_id, problems=(why, str(exc)), **evidence)
    if failed.equations_restored is not None:
        receipt_restored = evidence.get("equations_restored")
        if receipt_restored is not None and receipt_restored != failed.equations_restored:
            failed = replace(failed, problems=failed.problems + (
                "SW-Agent reported contradictory evidence about whether the equations were restored.",))
        evidence["equations_restored"] = receipt_restored is not False and failed.equations_restored
    dirty = tuple(row["detail"] for row in findings if row["kind"] == "assemblyComponentDirty"
                  and isinstance(row["detail"], str) and row["detail"])
    if dirty:
        evidence["dirty_components"] = tuple(dict.fromkeys(evidence.get("dirty_components", ()) + dirty))
        failed = replace(failed, problems=failed.problems + tuple(
            f"SW-Agent reported a newly modified component document for {name}." for name in dirty))
    return InspectionLanding(layer, change_id, failed_change=failed, problems=failed.problems,
                             notes=failed.notes, **evidence)
