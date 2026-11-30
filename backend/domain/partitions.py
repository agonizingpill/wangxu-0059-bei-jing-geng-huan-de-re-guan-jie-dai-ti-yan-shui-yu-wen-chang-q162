"""Retain successive physical partition and cross-flow inspections."""
from pydantic import BaseModel
from core.errors import DomainError
from domain.assets import Ref,zone
from domain.sweeps import sweep


class CheckInput(BaseModel):
    panel_a:Ref
    panel_b:Ref
    cross_flow:bool
    witness_ref:Ref


def latest_check(conn,code):
    return conn.execute("SELECT * FROM partition_checks WHERE sweep_code=%s ORDER BY id DESC LIMIT 1",(code,)).fetchone()


def note(conn,code,body,actor):
    measured=sweep(conn,code)
    compartment=zone(conn,measured["zone_code"],lock=True)
    if conn.execute("SELECT 1 FROM guest_zone_releases WHERE zone_code=%s",(compartment["code"],)).fetchone():
        raise DomainError(409,"Compartment already has a signed exchange release")
    if (body.panel_a,body.panel_b)!=(compartment["partition_a"],compartment["partition_b"]):
        raise DomainError(409,"Physical panel tags do not match this compartment")
    return conn.execute("INSERT INTO partition_checks(sweep_code,panel_a,panel_b,cross_flow,witness_ref,recorded_by) "
                        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
                        (code,body.panel_a,body.panel_b,body.cross_flow,body.witness_ref,actor)).fetchone()
