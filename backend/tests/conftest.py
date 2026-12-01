import os
from contextlib import contextmanager
from pathlib import Path

import pytest

# The config module requires these at import time.
os.environ.setdefault("DATABASE_URL", "postgresql://test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("PROJECT_ID", "test-project")
os.environ.setdefault("JWT_SECRET", "x" * 32)

import core.db as db_module
from core.passwords import encode_password
from domain import tasks
from tests.fake_db import FakeDB


@pytest.fixture
def memdb(monkeypatch):
    database = FakeDB()

    @contextmanager
    def fake_transaction():
        yield database.connect()

    monkeypatch.setattr(db_module, "transaction", fake_transaction)
    return database


def make_user(db, username, role):
    db.tables["users"].append({
        "id": db._next_id("users"), "username": username,
        "password": encode_password("pw-" + username), "role": role, "active": True,
    })


def seed_reference_data(db, extra=0):
    """Reproduce the demo reference curves (deterministic) plus optional supplemented curves."""
    from random import Random
    from psycopg.types.json import Jsonb
    rng = Random(5933)
    for i in range(12 + extra):
        profile = [1.12 + rng.uniform(-.17, .21) for _ in range(3 + i % 4)]
        profile.extend(.08 + rng.uniform(-.035, .07) for _ in range(8))
        if i % 3 == 0:
            profile.extend(1.14 + rng.uniform(-.15, .16) for _ in range(3))
        db.tables["historical_thermal_runs"].append(
            {"code": f"THERM-{i:02}", "deviations": Jsonb(profile)})


def seed_zone_and_probes(db):
    db.tables["bath_zones"].append({
        "code": "ZONE-BIRCH", "label": "桦泉二区",
        "partition_a": "PANEL-B-A", "partition_b": "PANEL-B-B"})
    for serial, correction in (("PROBE-AAA", .04), ("PROBE-BBB", -.03)):
        db.tables["instrument_certificates"].append({
            "serial": serial, "tag": "TAG-" + serial, "correction": correction,
            "valid_until": __import__("datetime").date(2035, 12, 31), "recorded_by": "admin"})


def steady_ticks(n=10):
    # Small dual-probe deviations -> low mean, low disagreement, decodes as steady.
    return [{"second_no": 5 * i, "deviation_a": .05, "deviation_b": .04} for i in range(n)]


def transition_ticks(n=10):
    # Large deviations throughout -> transition regime, no steady tail.
    return [{"second_no": 5 * i, "deviation_a": 1.2, "deviation_b": 1.15} for i in range(n)]


def insert_sweep(db, code, ticks, *, zone_code="ZONE-BIRCH", height=50.0, recorded_by="operator"):
    db.tables["thermal_sweeps"].append({
        "code": code, "zone_code": zone_code, "instrument_a": "PROBE-AAA",
        "instrument_b": "PROBE-BBB", "height_a_cm": height, "height_b_cm": height,
        "recorded_by": recorded_by, "measured_at": None})
    for tick in ticks:
        db.tables["thermal_ticks"].append({"sweep_code": code, **tick})


def run_queued_jobs(db, expect_failures=0, kinds=None):
    """Drain the job queue the way core.queue_worker.perform_one does.

    When ``kinds`` is given, only jobs of those kinds are processed; other queued
    jobs remain queued (used to keep an old-model decode pending until after a switch).
    """
    failures = []
    while True:
        queued = [j for j in db.tables["jobs"]
                  if j["status"] == "queued" and (kinds is None or j["kind"] in kinds)]
        if not queued:
            break
        job = queued[0]
        try:
            result = tasks.run(db.connect(), job["kind"], job["payload"])
            job["status"] = "succeeded"
            job["result"] = result
        except Exception as exc:  # mirror queue_worker: DomainError marks the job failed
            job["status"] = "failed"
            job["error"] = getattr(exc, "detail", str(exc))
            failures.append((job["id"], job["error"]))
    assert len(failures) == expect_failures, failures
    return failures


def sign_release(db, sweep_code, *, zone_code="ZONE-BIRCH", admin="admin"):
    from domain.partitions import CheckInput
    from domain.release import ReleaseInput, approve
    db.tables["partition_checks"].append({
        "id": db._next_id("partition_checks"), "sweep_code": sweep_code,
        "panel_a": "PANEL-B-A", "panel_b": "PANEL-B-B", "cross_flow": False,
        "witness_ref": "WIT-" + sweep_code, "recorded_by": "installer", "checked_at": None})
    body = ReleaseInput(sweep_code=sweep_code, certificate_ref="CERT-" + sweep_code)
    return approve(db.connect(), zone_code, body, admin)
