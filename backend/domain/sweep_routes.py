"""Expose paired recorded thermal sweeps and their timing."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.sweeps import SweepInput,capture,sweep

router=APIRouter(tags=["Thermal time series"])


@router.post("/zones/{code}/sweeps",status_code=201)
def measure(code:str,body:SweepInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return capture(conn,code,body,actor["username"])


@router.get("/sweeps/{code}")
def measurements(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return sweep(conn,code)
