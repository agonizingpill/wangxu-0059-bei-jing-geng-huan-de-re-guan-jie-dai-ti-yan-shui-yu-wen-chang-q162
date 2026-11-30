CREATE TABLE partition_checks(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sweep_code text NOT NULL REFERENCES thermal_sweeps(code), panel_a text NOT NULL,panel_b text NOT NULL,
    cross_flow boolean NOT NULL, witness_ref text NOT NULL UNIQUE, recorded_by text NOT NULL REFERENCES users(username),
    checked_at timestamptz NOT NULL DEFAULT now(), UNIQUE(sweep_code,id));
CREATE TABLE guest_zone_releases(zone_code text PRIMARY KEY REFERENCES bath_zones(code),
    sweep_code text NOT NULL REFERENCES thermal_decodes(sweep_code), check_id bigint NOT NULL, certificate_ref text NOT NULL UNIQUE,
    approved_by text NOT NULL REFERENCES users(username), approved_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(sweep_code,check_id) REFERENCES partition_checks(sweep_code,id));
