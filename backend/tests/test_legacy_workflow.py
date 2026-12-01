"""Regression coverage for the pre-existing sweep -> decode -> partition -> release workflow."""
import pytest

from core.errors import DomainError
from domain import decodes, release
from domain.gaussian_hmm import decode, decode_with_params, train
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


def _decode(db, code):
    decodes.queue(db.connect(), code)
    run_queued_jobs(db)
    return decodes.result(db.connect(), code)


def test_steady_sweep_can_be_signed_and_evidence_is_retained(world):
    insert_sweep(world, "SWP-OK", steady_ticks())
    verdict = _decode(world, "SWP-OK")
    assert verdict["stable_tail"] >= 4
    receipt = sign_release(world, "SWP-OK")
    assert receipt["sweep_code"] == "SWP-OK"
    # The signing-time stability basis is preserved on the receipt.
    basis = receipt["stability_basis"]
    assert basis["model_version_id"] == verdict["model_version_id"]
    assert basis["stable_tail"] == verdict["stable_tail"]
    assert "states" in basis["model"]
    assert release.receipt(world.connect(), "ZONE-BIRCH")["certificate_ref"] == "CERT-SWP-OK"


def test_transition_sweep_is_refused_for_signing(world):
    insert_sweep(world, "SWP-BAD", transition_ticks())
    verdict = _decode(world, "SWP-BAD")
    assert verdict["stable_tail"] < 4
    with pytest.raises(DomainError) as exc:
        sign_release(world, "SWP-BAD")
    assert exc.value.status == 409


def test_decode_is_idempotent_and_reuses_stored_verdict(world):
    insert_sweep(world, "SWP-IDEM", steady_ticks())
    first = _decode(world, "SWP-IDEM")
    # A second calculation returns the same row rather than overwriting it.
    second = decodes.calculate(world.connect(), "SWP-IDEM")
    assert second["sweep_code"] == first["sweep_code"]
    assert second["model_version_id"] == first["model_version_id"]
    assert len(world.tables["thermal_decodes"]) == 1


def test_frozen_params_match_a_fresh_train_decode(world):
    history, _digest = __import__("domain.history", fromlist=["training"]).training(world.connect())
    means, variances, starts, transitions = train(history)
    series = [0.05, 0.06, 0.04, 0.05, 0.07, 0.05, 0.04, 0.06]
    tail_live, metrics_live = decode(history, series)
    tail_frozen, metrics_frozen = decode_with_params(
        series, means.tolist(), variances.tolist(), starts.tolist(), transitions.tolist())
    assert tail_live == tail_frozen
    assert metrics_live["states"] == metrics_frozen["states"]


def test_stale_decode_request_after_switch_is_rejected(world):
    # A worker job pinned to a version that is no longer active must never produce a verdict.
    insert_sweep(world, "SWP-X", steady_ticks())
    active = _decode(world, "SWP-X")
    insert_sweep(world, "SWP-NEW", steady_ticks())
    with pytest.raises(DomainError) as exc:
        decodes.calculate(world.connect(), "SWP-NEW",
                          model_version_id=active["model_version_id"] + 999)
    assert exc.value.status == 409
    assert "Stale decoding job" in exc.value.detail
    assert decodes.result(world.connect(), "SWP-NEW", required=False) is None
