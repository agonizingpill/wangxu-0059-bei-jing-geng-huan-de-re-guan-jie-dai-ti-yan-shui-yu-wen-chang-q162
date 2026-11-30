"""Approve a compartment only with aligned, calibrated and independent physical proof."""
from pydantic import BaseModel
from core.errors import DomainError
from domain.assets import Ref,zone
from domain.decodes import result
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


def approve(conn,code,body,actor):
    zone(conn,code,lock=True)
    check_run=sweep(conn,body.sweep_code)
    if check_run["zone_code"]!=code:
        raise DomainError(409,"Sweep belongs to another physical compartment")
    if abs(check_run["height_a_cm"]-check_run["height_b_cm"])>2:
        raise DomainError(409,"The two calibrated probes need the same measurement height")
    testing=result(conn,body.sweep_code)
    if testing["stable_tail"]<4 or any(delta>.18 for delta in testing["model"]["calibrated_disagreements"][-4:]):
        raise DomainError(409,"Thermal readings need a consistent steady tail")
    physical=latest_check(conn,body.sweep_code)
    if not physical or physical["cross_flow"]:
        raise DomainError(409,"Independent partition evidence must exclude cross-flow")
    if actor in {check_run["recorded_by"],physical["recorded_by"]}:
        raise DomainError(409,"Readiness reviewer must differ from measurement and installation witnesses")
    return conn.execute("INSERT INTO guest_zone_releases(zone_code,sweep_code,check_id,certificate_ref,approved_by) "
                        "VALUES (%s,%s,%s,%s,%s) RETURNING *",
                        (code,body.sweep_code,physical["id"],body.certificate_ref,actor)).fetchone()
