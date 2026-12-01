"""In-memory PostgreSQL stand-in used only by the test suite.

The real application runs on PostgreSQL (see backend/migrations). This emulator implements
exactly the small SQL surface the domain layer uses, so business rules can be exercised
end-to-end without a database server in the test environment.
"""
from datetime import date, datetime, timezone
from psycopg.types.json import Jsonb


def _json_value(value):
    if isinstance(value, Jsonb):
        return getattr(value, "obj", None)
    return value


_BOOLEAN_COLUMNS = {"valid", "active", "passed", "cross_flow"}


def _to_native(value):
    # Normalize numpy arrays/scalars so jsonb storage holds plain Python values (as PostgreSQL would).
    try:
        import numpy as np
    except ImportError:
        return value
    if isinstance(value, np.ndarray):
        return [_to_native(item) for item in value.tolist()]
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, dict):
        return {key: _to_native(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_native(item) for item in value]
    return value


class FakeDBError(Exception):
    pass


class UniqueViolation(FakeDBError):
    pass


class ForeignKeyViolation(FakeDBError):
    pass


class Result:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class Cursor:
    def __init__(self, db):
        self.db = db

    def executemany(self, sql, seq):
        for params in seq:
            self.db.execute(sql, params)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# Tables that carry identity columns; values emulate GENERATED ALWAYS AS IDENTITY.
_IDENTITY = {
    "users", "audit_events", "jobs", "partition_checks",
    "thermal_model_versions",
}
_TABLES = {
    "users": ["id", "username", "password", "role", "active"],
    "audit_events": ["id", "request_id", "actor", "method", "path", "status", "happened_at"],
    "jobs": ["id", "kind", "payload", "status", "result", "error", "created_at", "completed_at"],
    "schema_migrations": ["name", "applied_at"],
    "bath_zones": ["code", "label", "partition_a", "partition_b"],
    "instrument_certificates": ["serial", "tag", "correction", "valid_until", "recorded_by"],
    "historical_thermal_runs": ["code", "deviations"],
    "thermal_sweeps": ["code", "zone_code", "instrument_a", "instrument_b",
                       "height_a_cm", "height_b_cm", "recorded_by", "measured_at"],
    "thermal_ticks": ["sweep_code", "second_no", "deviation_a", "deviation_b"],
    "thermal_decodes": ["sweep_code", "model", "stable_tail", "training_digest",
                        "model_version_id", "valid"],
    "thermal_model_versions": ["id", "status", "training_digest", "reference_sequences",
                               "means", "variances", "starts", "transition_matrix", "created_at"],
    "thermal_model_reevaluations": ["model_version_id", "sweep_code", "stable_tail",
                                    "passed", "model", "training_digest", "created_at"],
    "partition_checks": ["id", "sweep_code", "panel_a", "panel_b", "cross_flow",
                         "witness_ref", "recorded_by", "checked_at"],
    "guest_zone_releases": ["zone_code", "sweep_code", "check_id", "certificate_ref",
                            "approved_by", "approved_at", "stability_basis"],
}
_PRIMARY_KEY = {
    "users": ("id",), "audit_events": ("id",), "jobs": ("id",),
    "schema_migrations": ("name",), "bath_zones": ("code",),
    "instrument_certificates": ("serial",), "historical_thermal_runs": ("code",),
    "thermal_sweeps": ("code",), "thermal_ticks": ("sweep_code", "second_no"),
    "thermal_decodes": ("sweep_code",), "thermal_model_versions": ("id",),
    "thermal_model_reevaluations": ("model_version_id", "sweep_code"),
    "partition_checks": ("id",), "guest_zone_releases": ("zone_code",),
}
_FOREIGN_KEYS = {
    "thermal_sweeps": {"zone_code": ("bath_zones", "code"),
                       "instrument_a": ("instrument_certificates", "serial"),
                       "instrument_b": ("instrument_certificates", "serial"),
                       "recorded_by": ("users", "username")},
    "thermal_ticks": {"sweep_code": ("thermal_sweeps", "code")},
    "thermal_decodes": {"sweep_code": ("thermal_sweeps", "code"),
                        "model_version_id": ("thermal_model_versions", "id")},
    "thermal_model_reevaluations": {"model_version_id": ("thermal_model_versions", "id"),
                                    "sweep_code": ("thermal_sweeps", "code")},
    "partition_checks": {"sweep_code": ("thermal_sweeps", "code"),
                         "recorded_by": ("users", "username")},
    "guest_zone_releases": {"sweep_code": ("thermal_decodes", "sweep_code"),
                            "approved_by": ("users", "username")},
    "instrument_certificates": {"recorded_by": ("users", "username")},
}


_JSONB_COLUMNS = {
    "historical_thermal_runs": {"deviations"},
    "thermal_decodes": {"model"},
    "thermal_model_versions": {"means", "variances", "starts", "transition_matrix"},
    "thermal_model_reevaluations": {"model"},
    "jobs": {"payload", "result"},
    "guest_zone_releases": {"stability_basis"},
}


class FakeConn:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, params=None):
        return self.db.execute(sql, params)

    def cursor(self):
        return Cursor(self.db)

    def transaction(self):
        class _Tx:
            def __enter__(self_inner):
                return None

            def __exit__(self_inner, *exc):
                return False
        return _Tx()


class FakeDB:
    def __init__(self):
        self.tables = {name: [] for name in _TABLES}
        self._sequences = {name: 0 for name in _IDENTITY}
        self.locks = set()

    def connect(self):
        return FakeConn(self)

    # -- helpers -----------------------------------------------------------
    def _next_id(self, table):
        self._sequences[table] += 1
        return self._sequences[table]

    def _find(self, table, key_values):
        cols = _PRIMARY_KEY[table]
        for row in self.tables[table]:
            if all(row[c] == v for c, v in zip(cols, key_values)):
                return row
        return None

    def _check_fk(self, table, record):
        for col, (ref_table, ref_col) in _FOREIGN_KEYS.get(table, {}).items():
            value = record.get(col)
            if value is None:
                continue
            if not any(r[ref_col] == value for r in self.tables[ref_table]):
                raise ForeignKeyViolation(f"{table}.{col} -> {ref_table}.{ref_col}={value}")

    def execute(self, raw_sql, params=None):
        sql = " ".join(raw_sql.split())
        params = tuple(_json_value(p) for p in (params or ()))
        head = sql.split("(", 1)[0].strip().upper()
        if sql.startswith("SELECT pg_advisory_xact_lock"):
            self.locks.add(int(params[0]) if params else int(sql.split("(")[1].split(")")[0]))
            return Result([])
        if sql.startswith("SELECT current_date"):
            return Result([{"day": date(2026, 12, 1)}])
        if sql.startswith("INSERT INTO schema_migrations"):
            self.tables["schema_migrations"].append({"name": params[0], "applied_at": _now()})
            return Result([])
        if sql.startswith("SELECT name FROM schema_migrations"):
            return Result([dict(r) for r in self.tables["schema_migrations"]])
        if sql.startswith("INSERT INTO"):
            return self._insert(sql, params)
        if sql.startswith("SELECT"):
            return self._select(sql, params)
        if sql.startswith("UPDATE"):
            return self._update(sql, params)
        if sql.startswith("DELETE"):
            return self._delete(sql, params)
        raise FakeDBError(f"Unsupported SQL: {sql[:80]}")

    # -- insert ------------------------------------------------------------
    def _insert(self, sql, params):
        table = sql.split()[2].split("(", 1)[0]
        placeholders = sql.split("VALUES", 1)[1].count("%s")
        if placeholders != len(params):
            raise FakeDBError(f"{table}: {placeholders} placeholders but {len(params)} params")
        conflict = "ON CONFLICT DO NOTHING" in sql.upper()
        upsert = "ON CONFLICT" in sql.upper() and "DO UPDATE" in sql.upper()
        returning = "RETURNING" in sql.upper()
        returning_cols = self._returning_cols(sql)
        head_part = sql.split("VALUES")[0]
        if "(" in head_part:
            col_list = [c.strip() for c in head_part.rsplit("(", 1)[1].split(")", 1)[0].split(",")]
        else:
            col_list = list(_TABLES[table])
            if table in _IDENTITY:
                col_list = col_list[1:]
        # Literal values in the VALUES clause occupy no bind parameter; only %s columns take params.
        values_part = sql.split("VALUES", 1)[1].split("ON CONFLICT", 1)[0].split("RETURNING", 1)[0]
        value_tokens = [t.strip() for t in values_part.strip().strip("()").split(",")]
        bind_cols = [col for col, token in zip(col_list, value_tokens) if token == "%s"]
        if placeholders != len(params) or len(bind_cols) != len(params):
            raise FakeDBError(
                f"{table}: {placeholders} placeholders, {len(bind_cols)} bind columns, {len(params)} params")
        jsonb_cols = _JSONB_COLUMNS.get(table, set())
        record = {}
        for col, token in zip(col_list, value_tokens):
            if token == "%s":
                value = params[bind_cols.index(col)]
                if col in jsonb_cols and not isinstance(value, Jsonb):
                    value = Jsonb(_to_native(value))
                record[col] = value
            else:
                record[col] = _literal(token)
        if table in _IDENTITY and ("id" not in record or record.get("id") is None):
            record["id"] = self._next_id(table)
        for col in _TABLES[table]:
            record.setdefault(col, None)
        if table == "jobs":
            if record.get("status") is None:
                record["status"] = "queued"
            if record.get("created_at") is None:
                record["created_at"] = _now()
        if table == "thermal_decodes":
            record.setdefault("valid", True)
        if table == "thermal_model_reevaluations":
            record.setdefault("created_at", _now())
        if table in {"partition_checks", "guest_zone_releases", "thermal_sweeps"}:
            stamp = {"partition_checks": "checked_at", "guest_zone_releases": "approved_at",
                     "thermal_sweeps": "measured_at"}[table]
            record.setdefault(stamp, _now())
        existing = self._find(table, [record[c] for c in _PRIMARY_KEY[table]])
        if existing is not None:
            if conflict:
                self._hydrate(table, [existing])
                return Result([self._project(existing, returning_cols)] if returning else [])
            if upsert:
                conflict_cols = self._conflict_cols(sql)
                update_cols = self._do_update_cols(sql)
                for col in update_cols:
                    existing[col] = record[col]
                existing["created_at"] = _now()
                self._hydrate(table, [existing])
                return Result([self._project(existing, returning_cols)] if returning else [])
            raise UniqueViolation(f"{table} primary key exists")
        self._check_fk(table, record)
        self._check_unique(table, record)
        self.tables[table].append(record)
        self._hydrate(table, [record])
        return Result([self._project(record, returning_cols)] if returning else [])

    @staticmethod
    def _returning_cols(sql):
        if "RETURNING" not in sql.upper():
            return None
        fragment = sql.upper().split("RETURNING", 1)[1].strip()
        if fragment == "*":
            return None
        return [c.strip().lower() for c in fragment.split(",")]

    def _project(self, record, returning_cols):
        if returning_cols is None:
            return dict(record)
        return {c: record.get(c) for c in returning_cols}

    @staticmethod
    def _conflict_cols(sql):
        fragment = sql.upper().split("ON CONFLICT")[1].split("DO")[0]
        fragment = fragment.strip(" ()")
        return [c.strip() for c in fragment.split(",")] if fragment else []

    @staticmethod
    def _do_update_cols(sql):
        fragment = sql.split("DO UPDATE SET")[1].split("RETURNING")[0]
        cols = []
        for part in fragment.split(","):
            col = part.split("=")[0].strip()
            cols.append(col)
        return cols

    def _check_unique(self, table, record):
        # Emulate the explicit UNIQUE constraints declared in the migrations.
        unique_cols = {
            "users": [("username",)],
            "bath_zones": [("partition_a",), ("partition_b",)],
            "instrument_certificates": [("tag",)],
            "partition_checks": [("witness_ref",)],
            "guest_zone_releases": [("certificate_ref",)],
        }.get(table, [])
        if table == "thermal_model_versions":
            if record.get("status") == "active" and any(
                r["status"] == "active" and r["id"] != record.get("id")
                for r in self.tables[table]
            ):
                raise UniqueViolation("one active model version")
        for cols in unique_cols:
            for other in self.tables[table]:
                if all(other[c] == record[c] for c in cols):
                    raise UniqueViolation(f"{table}.{cols} unique")

    # -- select ------------------------------------------------------------
    def _hydrate(self, table, rows):
        jsonb_cols = _JSONB_COLUMNS.get(table, set())
        for row in rows:
            for col in jsonb_cols:
                if isinstance(row.get(col), Jsonb):
                    row[col] = _json_value(row[col])
        return rows

    def _select(self, sql, params):
        if "FROM thermal_model_versions v" in sql:
            return self._select_versions(sql, params)
        if "FROM thermal_model_reevaluations r" in sql:
            return self._select_reevaluations(sql, params)
        table = sql.split("FROM")[1].split()[0].strip()
        rows = [dict(r) for r in self.tables[table]]
        self._hydrate(table, rows)
        where, filters = self._where(sql)
        rows = [r for r in rows if _matches(r, where, params)]
        if "status='active'" in sql.replace(" ", "") and table == "thermal_model_versions":
            rows = [r for r in rows if r["status"] == "active"]
        if "status IN ('candidate','active')" in sql.replace(" ", ""):
            rows = [r for r in rows if r["status"] in ("candidate", "active")]
        if "status='candidate'" in sql.replace(" ", ""):
            rows = [r for r in rows if r["status"] == "candidate"]
        if "sweep_not_released" in filters:
            signed = {r["sweep_code"] for r in self.tables["guest_zone_releases"]}
            rows = [r for r in rows if r["sweep_code"] not in signed]
        if "NOT r.passed" in sql.replace(" ", "") and table == "thermal_model_reevaluations":
            rows = [r for r in rows if not r["passed"]]
        rows = _apply_order(sql, rows)
        if "LIMIT 1" in sql.upper():
            rows = rows[:1]
        if sql.upper().startswith("SELECT 1 "):
            return Result([{1: 1}] if rows else [])
        if sql.upper().startswith("SELECT COUNT(*)"):
            return Result([{"count": len(rows)}])
        return Result(rows)

    def _select_versions(self, sql, params):
        rows = []
        for version in self.tables["thermal_model_versions"]:
            vid = version["id"]
            reevals = [r for r in self.tables["thermal_model_reevaluations"]
                       if r["model_version_id"] == vid]
            row = dict(version)
            row["reevaluation_count"] = len(reevals)
            row["failed_count"] = sum(1 for r in reevals if not r["passed"])
            rows.append(row)
        where, _filters = self._where(sql)
        rows = [r for r in rows if _matches(r, where, params)]
        self._hydrate("thermal_model_versions", rows)
        return Result(_apply_order(sql, rows))

    def _select_reevaluations(self, sql, params):
        signed = {r["sweep_code"]: r["zone_code"] for r in self.tables["guest_zone_releases"]}
        rows = []
        for row in self.tables["thermal_model_reevaluations"]:
            joined = dict(row)
            joined["backs_release"] = row["sweep_code"] in signed
            rows.append(joined)
        where, _filters = self._where(sql)
        rows = [r for r in rows if _matches(r, where, params)]
        self._hydrate("thermal_model_reevaluations", rows)
        return Result(_apply_order(sql, rows))

    @staticmethod
    def _where(sql):
        """Return (operator clauses, set-based filters) for a WHERE fragment."""
        if " WHERE " not in sql.upper():
            return [], set()
        fragment = sql.upper().split(" WHERE ", 1)[1]
        for keyword in (" ORDER BY", " LIMIT", " GROUP BY"):
            fragment = fragment.split(keyword)[0]
        clauses = []
        filters = set()
        for part in fragment.split(" AND "):
            part = part.strip()
            if "IS NOT NULL" in part:
                continue
            if "NOTIN(SELECTSWEEP_CODEFROMGUEST_ZONE_RELEASES)" in part.replace(" ", ""):
                filters.add("sweep_not_released")
                continue
            if " IN (" in part or part.startswith("NOT IN"):
                continue
            bare = part.split(".")[-1]
            if bare.replace(".", "").isidentifier() and bare.lower() in _BOOLEAN_COLUMNS:
                clauses.append((bare.lower(), "=", "TRUE"))
                continue
            for op in (">=", "<=", "<>", "!=", "=", ">", "<"):
                if op in part:
                    col = part.split(op)[0].strip().lower().split(".")[-1]
                    rhs = part.split(op, 1)[1].strip()
                    clauses.append((col, op, rhs))
                    break
        return clauses, filters

    def _apply_filters(self, rows, filters):
        if "sweep_not_released" in filters:
            signed = {r["sweep_code"] for r in self.tables["guest_zone_releases"]}
            rows = [r for r in rows if r["sweep_code"] not in signed]
        return rows

    # -- update / delete ---------------------------------------------------
    def _update(self, sql, params):
        table = sql.split()[1]
        set_fragment = sql.split("SET", 1)[1].split("WHERE", 1)[0]
        assignments = []
        for part in set_fragment.split(","):
            col, value = part.split("=", 1)
            assignments.append((col.strip(), value.strip()))
        where, filters = self._where(sql)
        # Bind parameters appear in SET order first, then in WHERE order.
        param_iter = iter(params)
        set_values = {}
        for col, token in assignments:
            set_values[col] = self._resolve_value(token, None, param_iter)
        where_with_values = []
        for col, op, rhs in where:
            if "%S" in rhs.upper():
                where_with_values.append((col, op, next(param_iter)))
            else:
                literal = rhs.strip("'")
                if literal.upper() in ("TRUE", "FALSE"):
                    literal = literal.upper() == "TRUE"
                where_with_values.append((col, op, literal))
        candidates = [row for row in self.tables[table]
                      if _matches(row, where_with_values, ())]
        candidates = self._apply_filters(candidates, filters)
        for row in candidates:
            row.update(set_values)
        return Result([{"changed": len(candidates)}])

    def _delete(self, sql, params):
        table = sql.split()[2].split("(", 1)[0].split()[0]
        where, filters = self._where(sql)
        param_iter = iter(params)
        where_with_values = []
        for col, op, rhs in where:
            if "%S" in rhs.upper():
                where_with_values.append((col, op, next(param_iter)))
            else:
                where_with_values.append((col, op, rhs.strip("'")))
        before = len(self.tables[table])
        doomed = [row for row in self.tables[table]
                  if _matches(row, where_with_values, ())]
        doomed = self._apply_filters(doomed, filters)
        doomed_ids = {id(r) for r in doomed}
        self.tables[table] = [row for row in self.tables[table] if id(row) not in doomed_ids]
        return Result([{"deleted": before - len(self.tables[table])}])

    @staticmethod
    def _resolve_value(token, row, param_iter):
        token = token.strip()
        if token.startswith("%s"):
            return next(param_iter)
        if token.upper() in ("TRUE", "FALSE"):
            return token.upper() == "TRUE"
        if token.upper() == "NOW()":
            return _now()
        if token.startswith("'"):
            return token.strip("'")
        return row.get(token) if row else None


def _matches(row, clauses, params):
    """``params`` is either a tuple of bind values (SELECT path) or an iterator (UPDATE/DELETE)."""
    values = iter(params) if isinstance(params, (tuple, list)) else params
    for col, op, rhs in clauses:
        if not isinstance(rhs, str):
            expected = rhs  # already resolved to a Python value
        elif "%S" in rhs.upper():
            expected = next(values)
        else:
            expected = rhs.strip("'")
            if expected.upper() in ("TRUE", "FALSE"):
                expected = expected.upper() == "TRUE"
            elif expected.lstrip("-").replace(".", "").isdigit():
                expected = float(expected) if "." in expected else int(expected)
        actual = row.get(col)
        if isinstance(actual, str) and isinstance(expected, str):
            equal = actual.lower() == expected.lower()
        else:
            equal = actual == expected
        if op == "=" and not equal:
            return False
        if op == "<>" and equal:
            return False
        if op == ">=" and not (actual is not None and actual >= expected):
            return False
        if op == "<=" and not (actual is not None and actual <= expected):
            return False
        if op == ">" and not (actual is not None and actual > expected):
            return False
        if op == "<" and not (actual is not None and actual < expected):
            return False
    return True


def _apply_order(sql, rows):
    if "ORDER BY" not in sql.upper():
        return rows
    fragment = sql.upper().split("ORDER BY", 1)[1]
    for keyword in ("LIMIT",):
        fragment = fragment.split(keyword)[0]
    ordered = list(rows)
    for spec in reversed(fragment.split(",")):
        spec = spec.strip()
        col = spec.split()[0]
        reverse = "DESC" in spec
        ordered.sort(key=lambda r: (r.get(col) is None, r.get(col)), reverse=reverse)
    return ordered


def _now():
    return datetime.now(timezone.utc)


def _literal(token):
    token = token.strip()
    if token.upper() == "NULL":
        return None
    if token.upper() in ("TRUE", "FALSE"):
        return token.upper() == "TRUE"
    if token.startswith("'"):
        return token.strip("'")
    if token.lstrip("-").replace(".", "").isdigit():
        return float(token) if "." in token else int(token)
    return token
