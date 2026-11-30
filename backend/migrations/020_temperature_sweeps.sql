CREATE TABLE thermal_sweeps(code text PRIMARY KEY, zone_code text NOT NULL REFERENCES bath_zones(code),
    instrument_a text NOT NULL REFERENCES instrument_certificates(serial), instrument_b text NOT NULL REFERENCES instrument_certificates(serial),
    height_a_cm float NOT NULL,height_b_cm float NOT NULL, recorded_by text NOT NULL REFERENCES users(username),
    measured_at timestamptz NOT NULL DEFAULT now(), CHECK(instrument_a<>instrument_b));
CREATE TABLE thermal_ticks(sweep_code text REFERENCES thermal_sweeps(code), second_no integer CHECK(second_no>=0),
    deviation_a float NOT NULL,deviation_b float NOT NULL, PRIMARY KEY(sweep_code,second_no));
