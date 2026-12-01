"""Save model-based thermal states tied to one pair of instruments and one model version."""
from psycopg.types.json import Jsonb
from core.errors import DomainError
from core.jobs import enqueue
from domain.gaussian_hmm import decode_with_params
from domain.model_versions import active_version, ensure_active_version
from domain.sweeps import deviations,sweep


def result(conn,code,*,required=True):
    row=conn.execute(
        "SELECT * FROM thermal_decodes WHERE sweep_code=%s AND valid",(code,)
    ).fetchone()
    if not row and required:
        raise DomainError(409,"Current thermal sweep has no fitted state sequence for the active model")
    return row


def queue(conn,code):
    sweep(conn,code)
    version,_=ensure_active_version(conn)
    return enqueue(conn,"decode_bath",{"code":code,"model_version_id":version["id"]})


def calculate(conn,code,model_version_id=None):
    record=sweep(conn,code)
    conn.execute("SELECT * FROM bath_zones WHERE code=%s FOR UPDATE",(record["zone_code"],))
    stored=result(conn,code,required=False)
    if stored:
        return stored
    version,_=ensure_active_version(conn)
    # A job queued against an older model must never produce a usable verdict after the switch.
    if model_version_id is not None and int(model_version_id)!=int(version["id"]):
        raise DomainError(409,"Stale decoding job: the thermal model version was replaced; re-run the sweep decoding")
    points,differences=deviations(conn,record)
    tail,metrics=decode_with_params(points,version["means"],version["variances"],
                                    version["starts"],version["transition_matrix"])
    metrics["calibrated_disagreements"]=differences
    metrics["reference_sequences"]=version["reference_sequences"]
    return conn.execute(
        "INSERT INTO thermal_decodes(sweep_code,model,stable_tail,training_digest,model_version_id,valid) "
        "VALUES (%s,%s,%s,%s,%s,true) RETURNING *",
        (code,Jsonb(metrics),tail,version["training_digest"],version["id"])).fetchone()
