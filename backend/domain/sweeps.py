"""Capture paired traces at independently measured physical probe heights."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain.assets import Ref,instrument,today,zone


class Tick(BaseModel):
    second_no:int=Field(ge=0,le=600)
    deviation_a:float=Field(ge=-10,le=10)
    deviation_b:float=Field(ge=-10,le=10)


class SweepInput(BaseModel):
    code:Ref
    instrument_a:Ref
    instrument_b:Ref
    height_a_cm:float=Field(ge=1,le=130)
    height_b_cm:float=Field(ge=1,le=130)
    ticks:list[Tick]=Field(min_length=8,max_length=30)


def sweep(conn,code):
    head=conn.execute("SELECT * FROM thermal_sweeps WHERE code=%s",(code,)).fetchone()
    if not head:
        raise DomainError(404,"Thermal sweep was never recorded")
    ticks=conn.execute("SELECT * FROM thermal_ticks WHERE sweep_code=%s ORDER BY second_no",(code,)).fetchall()
    return {**head,"ticks":ticks}


def capture(conn,zone_code,body,actor):
    zone(conn,zone_code,lock=True)
    moment=today(conn)
    if body.instrument_a==body.instrument_b:
        raise DomainError(409,"The compartment needs two calibrated instruments")
    if any(instrument(conn,serial)["valid_until"]<moment for serial in (body.instrument_a,body.instrument_b)):
        raise DomainError(409,"Instrument calibration expires before this sweep")
    seconds=[tick.second_no for tick in body.ticks]
    if len(set(seconds))!=len(seconds) or any(b-a!=5 for a,b in zip(seconds,seconds[1:])):
        raise DomainError(422,"Sweep samples require consecutive five-second ticks")
    conn.execute("INSERT INTO thermal_sweeps(code,zone_code,instrument_a,instrument_b,height_a_cm,height_b_cm,recorded_by) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                 (body.code,zone_code,body.instrument_a,body.instrument_b,body.height_a_cm,body.height_b_cm,actor))
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO thermal_ticks VALUES (%s,%s,%s,%s)",
                           [(body.code,t.second_no,t.deviation_a,t.deviation_b) for t in body.ticks])
    return sweep(conn,body.code)


def deviations(conn,record):
    corrections=[instrument(conn,record[f"instrument_{side}"])["correction"] for side in ("a","b")]
    series=[]
    disagreement=[]
    for tick in record["ticks"]:
        a=tick["deviation_a"]+corrections[0]
        b=tick["deviation_b"]+corrections[1]
        series.append((abs(a)+abs(b))/2)
        disagreement.append(abs(a-b))
    return series,disagreement
