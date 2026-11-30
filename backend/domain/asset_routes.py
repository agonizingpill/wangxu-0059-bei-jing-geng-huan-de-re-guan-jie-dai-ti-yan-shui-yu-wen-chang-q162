"""Expose compartment and instrument certification inventory."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.assets import InstrumentInput,ZoneInput,add_zone,certify,instrument,zone

router=APIRouter(tags=["Physical field assets"])


@router.post("/zones",status_code=201)
def register_zone(body:ZoneInput,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_zone(conn,body)


@router.get("/zones/{code}")
def inventory(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return zone(conn,code)


@router.post("/instruments",status_code=201)
def register_instrument(body:InstrumentInput,actor=Depends(allow("admin"))):
    with transaction() as conn:
        return certify(conn,body,actor["username"])


@router.get("/instruments/{code}")
def calibration(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return instrument(conn,code)
