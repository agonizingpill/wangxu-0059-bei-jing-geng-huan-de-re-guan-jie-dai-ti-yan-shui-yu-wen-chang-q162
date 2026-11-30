"""Populate synthetic relative temperature sequences and two calibration tags."""
from random import Random
from psycopg.types.json import Jsonb


def seed(conn):
    conn.execute("INSERT INTO bath_zones VALUES ('ZONE-BIRCH','桦泉体验馆接待二区','PANEL-B-A','PANEL-B-B') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO instrument_certificates VALUES ('PROBE-AAA','CAL-B-01',.04,'2035-12-31','admin'),"
                 "('PROBE-BBB','CAL-B-02',-.03,'2035-12-31','admin') ON CONFLICT DO NOTHING")
    rng=Random(5933)
    rows=[]
    for i in range(12):
        profile=[1.12+rng.uniform(-.17,.21) for _ in range(3+i%4)]
        profile.extend(.08+rng.uniform(-.035,.07) for _ in range(8))
        if i%3==0:
            profile.extend(1.14+rng.uniform(-.15,.16) for _ in range(3))
        rows.append((f"THERM-{i:02}",Jsonb(profile)))
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO historical_thermal_runs VALUES (%s,%s) ON CONFLICT DO NOTHING",rows)
