"""Approve a compartment only with aligned, calibrated and independent physical proof."""
from pydantic import BaseModel
from psycopg.types.json import Jsonb
from core.errors import DomainError
from domain.assets import Ref,zone
from domain.decodes import result
from domain.model_versions import queue_for_candidates
from domain.partitions import latest_check
from domain.sweeps import sweep


class ReleaseInput(BaseModel):
    sweep_code:Ref
    certificate_ref:Ref


def receipt(conn,code):
    row=conn.execute("SELECT * FROM guest_zone_releases WHERE zone_code=%s",(code,)).fetchone()
    if not row:
        raise DomainError(404,"Zone has no readiness receipt")
    return row


def _stability_basis(testing):
    """Freeze the exact model verdict the reviewer relied on at signing time."""
    return {
        "sweep_code":testing["sweep_code"],
        "model_version_id":testing["model_version_id"],
        "training_digest":testing["training_digest"],
        "stable_tail":testing["stable_tail"],
        "model":testing["model"],
    }


def approve(conn,code,body,actor):
    zone(conn,code,lock=True)
    check_run=sweep(conn,body.sweep_code)
    if check_run["zone_code"]!=code:
        raise DomainError(409,"Sweep belongs to another physical compartment")
    if abs(check_run["height_a_cm"]-check_run["height_b_cm"])>2:
        raise DomainError(409,"The two calibrated probes need the same measurement height")
    # Only a valid verdict under the currently active model can back a new receipt.
    testing=result(conn,body.sweep_code)
    if testing["stable_tail"]<4 or any(delta>.18 for delta in testing["model"]["calibrated_disagreements"][-4:]):
        raise DomainError(409,"Thermal readings need a consistent steady tail")
    physical=latest_check(conn,body.sweep_code)
    if not physical or physical["cross_flow"]:
        raise DomainError(409,"Independent partition evidence must exclude cross-flow")
    if actor in {check_run["recorded_by"],physical["recorded_by"]}:
        raise DomainError(409,"Readiness reviewer must differ from measurement and installation witnesses")
    receipt_row=conn.execute(
        "INSERT INTO guest_zone_releases(zone_code,sweep_code,check_id,certificate_ref,approved_by,stability_basis) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code,body.sweep_code,physical["id"],body.certificate_ref,actor,
         Jsonb(_stability_basis(testing)))).fetchone()
    # Receipts signed while a candidate is on trial must themselves be re-evaluated before any switch.
    queue_for_candidates(conn,body.sweep_code)
    return receipt_row
