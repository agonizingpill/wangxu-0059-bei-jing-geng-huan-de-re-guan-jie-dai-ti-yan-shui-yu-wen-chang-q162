"""End-to-end business rules for retrained thermal-model trial, gating and one-shot switch."""
import pytest
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import decodes, model_versions, release
from domain.decodes import calculate, queue as queue_decode
from domain.model_versions import (activate, create_candidate, get_version,
                                   reevaluate_calculate, reevaluation_status)
from tests.conftest import (insert_sweep, make_user, run_queued_jobs, seed_reference_data,
                            seed_zone_and_probes, sign_release, steady_ticks, transition_ticks)


@pytest.fixture
def world(memdb):
    make_user(memdb, "admin", "admin")
    make_user(memdb, "operator", "operator")
    make_user(memdb, "installer", "operator")
    make_user(memdb, "viewer", "viewer")
    seed_zone_and_probes(memdb)
    seed_reference_data(memdb)
    return memdb


def decode_sweep(db, code):
    queue_decode(db.connect(), code)
    run_queued_jobs(db)
    return decodes.result(db.connect(), code)


# 1. First decode bootstraps an active model version and stamps every verdict with it.
def test_first_decode_bootstraps_active_version(world):
    insert_sweep(world, "SWP-1", steady_ticks())
    verdict = decode_sweep(world, "SWP-1")
    active = model_versions.active_version(world.connect())
    assert active["status"] == "active"
    assert verdict["model_version_id"] == active["id"]
    assert verdict["valid"] is True
    assert len(verdict["training_digest"]) == 64


# 2. Candidate creation retrains on the supplemented references and re-evaluates every existing sweep.
def test_candidate_retrain_queues_reevaluation_of_all_sweeps(world):
    insert_sweep(world, "SWP-1", steady_ticks())
    insert_sweep(world, "SWP-2", steady_ticks())
    decode_sweep(world, "SWP-1")
    decode_sweep(world, "SWP-2")
    before = model_versions.active_version(world.connect())

    # Supplement more reference curves, then build the candidate.
    seed_reference_data(world, extra=4)
    outcome = create_candidate(world.connect())
    candidate = outcome["version"]
    assert candidate["status"] == "candidate"
    assert candidate["training_digest"] != before["training_digest"]
    assert len(outcome["jobs"]) == 2  # one trial re-evaluation per existing sweep

    run_queued_jobs(world)
    status = reevaluation_status(world.connect(), candidate["id"])
    assert status["reevaluated"] == 2
    assert status["failed"] == []
    # The operational decode table is untouched by the trial.
    assert decodes.result(world.connect(), "SWP-1")["model_version_id"] == before["id"]


# 3. A signed receipt whose sweep no longer passes blocks activation; passing all flips the switch.
def test_activation_blocked_when_signed_sweep_fails_reevaluation(world):
    insert_sweep(world, "SWP-GOOD", steady_ticks())
    good = decode_sweep(world, "SWP-GOOD")
    receipt = sign_release(world, "SWP-GOOD")
    assert receipt["stability_basis"]["model_version_id"] == good["model_version_id"]

    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    run_queued_jobs(world)

    # Simulate the retrained model reading the signed sweep as transitional: overwrite its trial verdict.
    signed_reeval = next(
        r for r in world.tables["thermal_model_reevaluations"]
        if r["model_version_id"] == candidate["id"] and r["sweep_code"] == "SWP-GOOD")
    signed_reeval["passed"] = False
    signed_reeval["stable_tail"] = 0

    with pytest.raises(DomainError) as exc:
        activate(world.connect(), candidate["id"])
    assert exc.value.status == 409
    blocked = [b["sweep_code"] for b in exc.value.detail["blockers"]]
    assert "SWP-GOOD" in blocked
    # Switch must not have happened.
    assert get_version(world.connect(), candidate["id"])["status"] == "candidate"


# 4. Pending (not yet computed) re-evaluation also blocks activation.
def test_activation_blocked_while_pending(world):
    insert_sweep(world, "SWP-1", steady_ticks())
    decode_sweep(world, "SWP-1")
    sign_release(world, "SWP-1")
    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    # Do not drain the queue -> re-evaluation still pending.
    with pytest.raises(DomainError) as exc:
        activate(world.connect(), candidate["id"])
    assert exc.value.detail["blockers"][0]["reason"] == "pending re-evaluation"


# 5. All signed receipts re-pass: one-shot activation supersedes the old model and keeps evidence.
def test_successful_activation_switches_and_preserves_signed_evidence(world):
    insert_sweep(world, "SWP-SIGNED", steady_ticks())
    old_verdict = decode_sweep(world, "SWP-SIGNED")
    old_id = old_verdict["model_version_id"]
    sign_release(world, "SWP-SIGNED")

    # An unsigned sweep keeps an old-model verdict that must lose force on switch.
    insert_sweep(world, "SWP-UNSIGNED", steady_ticks())
    decode_sweep(world, "SWP-UNSIGNED")

    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    run_queued_jobs(world)
    assert reevaluation_status(world.connect(), candidate["id"])["failed"] == []

    outcome = activate(world.connect(), candidate["id"])
    assert outcome["activated"]["status"] == "active"
    assert get_version(world.connect(), old_id)["status"] == "superseded"

    # Signed receipt remains queryable with its original signing-time stability basis.
    kept = release.receipt(world.connect(), "ZONE-BIRCH")
    assert kept["stability_basis"]["training_digest"] == old_verdict["training_digest"]
    signed_decode = world.tables["thermal_decodes"]
    signed_row = next(r for r in signed_decode if r["sweep_code"] == "SWP-SIGNED")
    assert signed_row["valid"] is True  # evidence backing a receipt is preserved

    # Unsigned old verdict loses force immediately and cannot be used to sign anymore.
    assert decodes.result(world.connect(), "SWP-UNSIGNED", required=False) is None
    with pytest.raises(DomainError) as exc:
        release.approve(
            world.connect(), "ZONE-BIRCH",
            release.ReleaseInput(sweep_code="SWP-UNSIGNED", certificate_ref="CERT-UNSIGNED"),
            "admin")
    assert exc.value.status == 409


# 6. After switch the unsigned sweep must be recalculated under the new model before signing.
def test_recalculate_under_new_model_restores_signing(world):
    world.tables["bath_zones"].append({
        "code": "ZONE-CEDAR", "label": "桦泉三区",
        "partition_a": "PANEL-C-A", "partition_b": "PANEL-C-B"})
    insert_sweep(world, "SWP-UNSIGNED", steady_ticks(), zone_code="ZONE-CEDAR")
    decode_sweep(world, "SWP-UNSIGNED")
    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    run_queued_jobs(world)
    activate(world.connect(), candidate["id"])
    assert decodes.result(world.connect(), "SWP-UNSIGNED", required=False) is None

    # Fresh decode under the active model.
    new_verdict = calculate(world.connect(), "SWP-UNSIGNED")
    assert new_verdict["model_version_id"] == candidate["id"]
    receipt = sign_release(world, "SWP-UNSIGNED", zone_code="ZONE-CEDAR")
    assert receipt["stability_basis"]["model_version_id"] == candidate["id"]


# 7. A decode job queued against the old model but executed after switch fails and writes no verdict.
def test_late_old_model_job_cannot_restore_eligibility(world):
    insert_sweep(world, "SWP-LATE", steady_ticks())
    # Establish the current active model, then queue a decode against it without running.
    insert_sweep(world, "SWP-BOOT", steady_ticks())
    old_version_id = decode_sweep(world, "SWP-BOOT")["model_version_id"]
    queue_decode(world.connect(), "SWP-LATE")

    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    # Process only trial re-evaluations; the old-model decode for SWP-LATE must stay queued.
    run_queued_jobs(world, kinds=("reevaluate_bath",))
    assert any(j["status"] == "queued" and j["kind"] == "decode_bath"
               and j["payload"]["code"] == "SWP-LATE" for j in world.tables["jobs"])
    activate(world.connect(), candidate["id"])
    assert old_version_id != candidate["id"]

    failures = run_queued_jobs(world, expect_failures=1)
    assert "Stale decoding job" in failures[0][1]
    # No usable verdict exists, so signing stays impossible until a new active-model decode runs.
    assert decodes.result(world.connect(), "SWP-LATE", required=False) is None


# 8. A receipt signed during the trial is automatically re-evaluated and gates the switch.
def test_receipt_signed_during_trial_gets_reevaluated(world):
    insert_sweep(world, "SWP-EARLY", steady_ticks())
    decode_sweep(world, "SWP-EARLY")
    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    run_queued_jobs(world)

    # Sign a brand-new receipt while the candidate is still on trial.
    insert_sweep(world, "SWP-MIDTRIAL", steady_ticks())
    decode_sweep(world, "SWP-MIDTRIAL")
    sign_release(world, "SWP-MIDTRIAL")
    # Approving enqueued a candidate re-evaluation for the new sweep.
    run_queued_jobs(world)
    status = reevaluation_status(world.connect(), candidate["id"])
    codes = {row["sweep_code"] for row in status["rows"]}
    assert "SWP-MIDTRIAL" in codes
    assert status["failed"] == []

    outcome = activate(world.connect(), candidate["id"])
    assert outcome["activated"]["id"] == candidate["id"]


# 9. Duplicate candidate for the same reference set is rejected.
def test_duplicate_candidate_rejected(world):
    insert_sweep(world, "SWP-1", steady_ticks())
    decode_sweep(world, "SWP-1")
    seed_reference_data(world, extra=4)
    first = create_candidate(world.connect())["version"]
    run_queued_jobs(world)
    # No further reference change: the same digest already has a candidate.
    with pytest.raises(DomainError) as exc:
        create_candidate(world.connect())
    assert exc.value.status == 409
    assert first["status"] == "candidate"


# 10. Re-evaluation uses the frozen candidate parameters: transition sweep fails the stability gate.
def test_transition_sweep_fails_reevaluation_gate(world):
    insert_sweep(world, "SWP-TRANS", transition_ticks())
    seed_reference_data(world, extra=4)
    candidate = create_candidate(world.connect())["version"]
    run_queued_jobs(world)
    row = next(r for r in world.tables["thermal_model_reevaluations"]
               if r["model_version_id"] == candidate["id"] and r["sweep_code"] == "SWP-TRANS")
    assert row["passed"] is False
    assert row["stable_tail"] == 0
