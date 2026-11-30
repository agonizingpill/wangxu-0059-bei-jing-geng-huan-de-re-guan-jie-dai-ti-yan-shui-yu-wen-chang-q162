"""Expose physical compartment witness and release operations."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.partitions import CheckInput,latest_check,note
from domain.release import ReleaseInput,approve,receipt

router=APIRouter(tags=["Compartment readiness"])


@router.post("/sweeps/{code}/partitions",status_code=201)
def inspect(code:str,body:CheckInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return note(conn,code,body,actor["username"])


@router.get("/sweeps/{code}/partitions")
def latest(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        found=latest_check(conn,code)
        if not found:
            raise DomainError(404,"No physical partition check yet")
        return found


@router.post("/zones/{code}/release",status_code=201)
def sign(code:str,body:ReleaseInput,actor=Depends(allow("admin"))):
    with transaction() as conn:
        return approve(conn,code,body,actor["username"])


@router.get("/zones/{code}/release")
def read(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return receipt(conn,code)
