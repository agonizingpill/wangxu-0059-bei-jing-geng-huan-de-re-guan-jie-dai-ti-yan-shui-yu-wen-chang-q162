"""Catalogue two physical partition labels and independent instrument certificates."""
from datetime import date
from typing import Annotated
from pydantic import BaseModel,Field,StringConstraints
from core.errors import DomainError

Ref=Annotated[str,StringConstraints(strip_whitespace=True,pattern=r"^[A-Z0-9-]{3,34}$")]


class ZoneInput(BaseModel):
    code:Ref
    label:str=Field(min_length=3,max_length=96)
    partition_a:Ref
    partition_b:Ref


class InstrumentInput(BaseModel):
    serial:Ref
    tag:Ref
    correction:float=Field(ge=-.5,le=.5)
    valid_until:date


def zone(conn,code,*,lock=False):
    sql="SELECT * FROM bath_zones WHERE code=%s"
    row=conn.execute(sql+(" FOR UPDATE" if lock else ""),(code,)).fetchone()
    if not row:
        raise DomainError(404,"Physical bath compartment not found")
    return row


def instrument(conn,code):
    row=conn.execute("SELECT * FROM instrument_certificates WHERE serial=%s",(code,)).fetchone()
    if not row:
        raise DomainError(404,"Calibrated instrument not found")
    return row


def today(conn):
    return conn.execute("SELECT current_date AS day").fetchone()["day"]


def add_zone(conn,body):
    if body.partition_a==body.partition_b:
        raise DomainError(422,"Two independent physical partition markers are required")
    return conn.execute("INSERT INTO bath_zones VALUES (%s,%s,%s,%s) RETURNING *",
                        (body.code,body.label,body.partition_a,body.partition_b)).fetchone()


def certify(conn,body,actor):
    if body.valid_until<today(conn):
        raise DomainError(422,"Cannot register an expired calibration")
    return conn.execute("INSERT INTO instrument_certificates VALUES (%s,%s,%s,%s,%s) RETURNING *",
                        (body.serial,body.tag,body.correction,body.valid_until,actor)).fetchone()
