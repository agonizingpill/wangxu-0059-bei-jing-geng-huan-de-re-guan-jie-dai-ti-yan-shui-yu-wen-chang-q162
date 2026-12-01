"""Expose thermal model version trials: candidate retraining, re-evaluation and one-shot activation."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.model_versions import (activate,create_candidate,get_version,list_versions,
                                   reevaluate_queue,reevaluation_status)

router=APIRouter(tags=["Thermal model versions"])


@router.post("/thermal-model/candidates",status_code=201)
def retrain(_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return create_candidate(conn)


@router.get("/thermal-model/versions")
def versions(_actor=Depends(allow())):
    with transaction() as conn:
        return list_versions(conn)


@router.get("/thermal-model/versions/{version_id}")
def version_detail(version_id:int,_actor=Depends(allow())):
    with transaction() as conn:
        return get_version(conn,version_id)


@router.post("/thermal-model/versions/{version_id}/reevaluations/{sweep_code}",status_code=202)
def reevaluate(version_id:int,sweep_code:str,_actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return {"job":reevaluate_queue(conn,version_id,sweep_code)}


@router.get("/thermal-model/versions/{version_id}/reevaluations")
def reevaluations(version_id:int,_actor=Depends(allow())):
    with transaction() as conn:
        return reevaluation_status(conn,version_id)


@router.post("/thermal-model/versions/{version_id}/activate",status_code=200)
def switch(version_id:int,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return activate(conn,version_id)
