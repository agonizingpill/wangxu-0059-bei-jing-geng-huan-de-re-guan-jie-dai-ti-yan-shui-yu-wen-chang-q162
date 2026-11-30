"""Validate calibration sequences used to learn latent temperature regimes."""
from hashlib import sha256
import json
from typing import Annotated
from pydantic import BaseModel,Field
from psycopg.types.json import Jsonb
from core.errors import DomainError
from domain.assets import Ref

Deviation=Annotated[float,Field(ge=0,le=10)]


class HistoryInput(BaseModel):
    code:Ref
    deviations:list[Deviation]=Field(min_length=8,max_length=30)


def insert(conn,body):
    return conn.execute("INSERT INTO historical_thermal_runs VALUES (%s,%s) RETURNING *",
                        (body.code,Jsonb(body.deviations))).fetchone()


def training(conn):
    rows=conn.execute("SELECT * FROM historical_thermal_runs ORDER BY code").fetchall()
    if len(rows)<6:
        raise DomainError(409,"At least six known reference sequences are required")
    return [row["deviations"] for row in rows],sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
