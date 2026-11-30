"""Save model-based thermal states tied to one pair of instruments."""
from psycopg.types.json import Jsonb
from core.errors import DomainError
from core.jobs import enqueue
from domain.assets import zone
from domain.gaussian_hmm import decode
from domain.history import training
from domain.sweeps import deviations,sweep


def result(conn,code,*,required=True):
    row=conn.execute("SELECT * FROM thermal_decodes WHERE sweep_code=%s",(code,)).fetchone()
    if not row and required:
        raise DomainError(409,"Current thermal sweep has no fitted state sequence")
    return row


def queue(conn,code):
    sweep(conn,code)
    return enqueue(conn,"decode_bath",{"code":code})


def calculate(conn,code):
    record=sweep(conn,code)
    zone(conn,record["zone_code"],lock=True)
    stored=result(conn,code,required=False)
    if stored:
        return stored
    history,digest=training(conn)
    points,differences=deviations(conn,record)
    tail,metrics=decode(history,points)
    metrics["calibrated_disagreements"]=differences
    return conn.execute("INSERT INTO thermal_decodes VALUES (%s,%s,%s,%s) RETURNING *",
                        (code,Jsonb(metrics),tail,digest)).fetchone()
