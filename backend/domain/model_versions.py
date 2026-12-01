"""Version the thermal model: retrain on supplemented references, trial re-evaluation, one-shot activation."""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from core.jobs import enqueue
from domain.gaussian_hmm import decode_with_params, train
from domain.history import training
from domain.sweeps import deviations, sweep

# Same thermal gate used when signing a readiness receipt: tail length plus last-four dual-probe disagreement.
STEADY_TAIL_MIN = 4
DISAGREEMENT_LIMIT = 0.18


def _as_params(version):
    return (version["means"], version["variances"], version["starts"], version["transition_matrix"])


def active_version(conn, *, lock=False):
    sql = "SELECT * FROM thermal_model_versions WHERE status='active' ORDER BY id"
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(sql).fetchone()
    if not row:
        raise DomainError(409, "No active thermal model version yet")
    return row


def ensure_active_version(conn):
    """Bootstrap an active version from the current reference set on first use (pre-existing workflow)."""
    existing = conn.execute(
        "SELECT * FROM thermal_model_versions WHERE status='active' ORDER BY id"
    ).fetchone()
    if existing:
        return existing, False
    history, digest = training(conn)
    means, variances, starts, transitions = train(history)
    version = conn.execute(
        "INSERT INTO thermal_model_versions(status,training_digest,reference_sequences,means,variances,starts,transition_matrix) "
        "VALUES ('active',%s,%s,%s,%s,%s,%s) RETURNING *",
        (digest, len(history), Jsonb(means.tolist()), Jsonb(variances.tolist()),
         Jsonb(starts.tolist()), Jsonb(transitions.tolist())),
    ).fetchone()
    return version, True


def list_versions(conn):
    return conn.execute(
        "SELECT v.*, "
        "(SELECT count(*) FROM thermal_model_reevaluations r WHERE r.model_version_id=v.id) AS reevaluation_count, "
        "(SELECT count(*) FROM thermal_model_reevaluations r WHERE r.model_version_id=v.id AND NOT r.passed) AS failed_count "
        "FROM thermal_model_versions v ORDER BY v.id"
    ).fetchall()


def get_version(conn, version_id, *, expected_status=None):
    row = conn.execute("SELECT * FROM thermal_model_versions WHERE id=%s", (version_id,)).fetchone()
    if not row:
        raise DomainError(404, "Thermal model version not found")
    if expected_status and row["status"] != expected_status:
        raise DomainError(409, f"Model version is {row['status']}, not {expected_status}")
    return row


def _all_sweep_codes(conn):
    return [row["code"] for row in conn.execute("SELECT code FROM thermal_sweeps ORDER BY code").fetchall()]


def _candidate_digests(conn):
    return {
        row["training_digest"]
        for row in conn.execute(
            "SELECT training_digest FROM thermal_model_versions WHERE status IN ('candidate','active')"
        ).fetchall()
    }


def create_candidate(conn):
    """Retrain on the currently stored reference sequences and queue trial re-evaluation of every sweep."""
    history, digest = training(conn)
    if digest in _candidate_digests(conn):
        raise DomainError(409, "An active or candidate model already covers these reference sequences")
    means, variances, starts, transitions = train(history)
    version = conn.execute(
        "INSERT INTO thermal_model_versions(status,training_digest,reference_sequences,means,variances,starts,transition_matrix) "
        "VALUES ('candidate',%s,%s,%s,%s,%s,%s) RETURNING *",
        (digest, len(history), Jsonb(means.tolist()), Jsonb(variances.tolist()),
         Jsonb(starts.tolist()), Jsonb(transitions.tolist())),
    ).fetchone()
    jobs = [reevaluate_queue(conn, version["id"], code) for code in _all_sweep_codes(conn)]
    return {"version": version, "jobs": jobs}


def reevaluate_queue(conn, version_id, sweep_code):
    get_version(conn, version_id)  # candidate/superseded rows remain valid historical trial evidence
    sweep(conn, sweep_code)
    return enqueue(conn, "reevaluate_bath", {"model_version_id": version_id, "code": sweep_code})


def queue_for_candidates(conn, sweep_code):
    """A receipt signed during the trial must itself be re-evaluated before any switch."""
    return [
        reevaluate_queue(conn, row["id"], sweep_code)
        for row in conn.execute(
            "SELECT id FROM thermal_model_versions WHERE status='candidate' ORDER BY id"
        ).fetchall()
    ]


def _passes(tail, differences):
    return tail >= STEADY_TAIL_MIN and not any(delta > DISAGREEMENT_LIMIT for delta in differences[-4:])


def reevaluate_calculate(conn, version_id, code):
    version = get_version(conn, version_id)
    record = sweep(conn, code)
    points, differences = deviations(conn, record)
    tail, metrics = decode_with_params(points, *_as_params(version))
    metrics["calibrated_disagreements"] = differences
    passed = _passes(tail, differences)
    return conn.execute(
        "INSERT INTO thermal_model_reevaluations(model_version_id,sweep_code,stable_tail,passed,model,training_digest) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (model_version_id,sweep_code) DO UPDATE SET "
        "stable_tail=EXCLUDED.stable_tail,passed=EXCLUDED.passed,model=EXCLUDED.model,"
        "training_digest=EXCLUDED.training_digest,created_at=now() RETURNING *",
        (version_id, code, tail, passed, Jsonb(metrics), version["training_digest"]),
    ).fetchone()


def reevaluation_status(conn, version_id):
    get_version(conn, version_id)
    rows = conn.execute(
        "SELECT r.sweep_code,r.passed,r.stable_tail,r.created_at,"
        "gz.zone_code IS NOT NULL AS backs_release "
        "FROM thermal_model_reevaluations r "
        "LEFT JOIN guest_zone_releases gz ON gz.sweep_code=r.sweep_code "
        "WHERE r.model_version_id=%s ORDER BY r.sweep_code",
        (version_id,),
    ).fetchall()
    return {
        "model_version_id": version_id,
        "total_sweeps": len(_all_sweep_codes(conn)),
        "reevaluated": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "failed": [row["sweep_code"] for row in rows if not row["passed"]],
        "rows": rows,
    }


def _activation_blockers(conn, version_id):
    """Every signed readiness receipt (including those signed mid-trial) must still pass on the new model."""
    releases = conn.execute(
        "SELECT gz.zone_code,gz.sweep_code FROM guest_zone_releases gz ORDER BY gz.zone_code"
    ).fetchall()
    blockers = []
    for release in releases:
        row = conn.execute(
            "SELECT passed FROM thermal_model_reevaluations WHERE model_version_id=%s AND sweep_code=%s",
            (version_id, release["sweep_code"]),
        ).fetchone()
        if row is None:
            blockers.append({"zone_code": release["zone_code"], "sweep_code": release["sweep_code"],
                             "reason": "pending re-evaluation"})
        elif not row["passed"]:
            blockers.append({"zone_code": release["zone_code"], "sweep_code": release["sweep_code"],
                             "reason": "no longer meets the stability gate"})
    return blockers


def activate(conn, version_id):
    """One-shot switch, allowed only when every signed receipt still passes the retrained model."""
    conn.execute("SELECT pg_advisory_xact_lock(884302)")
    candidate = get_version(conn, version_id, expected_status="candidate")
    blockers = _activation_blockers(conn, version_id)
    if blockers:
        raise DomainError(409, {"detail": "Retrained model cannot be activated", "blockers": blockers})
    conn.execute(
        "UPDATE thermal_model_versions SET status='superseded' WHERE status='active'"
    )
    conn.execute(
        "UPDATE thermal_model_versions SET status='active' WHERE id=%s", (version_id,)
    )
    # Old verdicts for compartments with no signed receipt lose force immediately and must be
    # recalculated under the new model; verdicts backing a signed receipt stay as evidence.
    conn.execute(
        "DELETE FROM thermal_decodes WHERE model_version_id IS NOT NULL AND model_version_id<>%s "
        "AND sweep_code NOT IN (SELECT sweep_code FROM guest_zone_releases)",
        (version_id,),
    )
    return {"activated": get_version(conn, version_id), "blockers": []}
