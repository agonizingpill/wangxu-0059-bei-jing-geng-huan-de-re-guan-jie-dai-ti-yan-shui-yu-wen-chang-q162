"""Expose reference sequences and worker-backed hidden state decoding."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.decodes import queue,result
from domain.history import HistoryInput,insert

router=APIRouter(tags=["Gaussian HMM"])


@router.post("/thermal-reference",status_code=201)
def history(body:HistoryInput,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return insert(conn,body)


@router.post("/sweeps/{code}/decode",status_code=202)
def analyze(code:str,_actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return {"job":queue(conn,code)}


@router.get("/sweeps/{code}/decode")
def see(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return result(conn,code)
