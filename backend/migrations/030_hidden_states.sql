CREATE TABLE historical_thermal_runs(code text PRIMARY KEY, deviations jsonb NOT NULL CHECK(jsonb_typeof(deviations)='array'));
CREATE TABLE thermal_decodes(sweep_code text PRIMARY KEY REFERENCES thermal_sweeps(code), model jsonb NOT NULL,
    stable_tail integer NOT NULL CHECK(stable_tail>=0), training_digest text NOT NULL CHECK(length(training_digest)=64));
