CREATE TABLE thermal_model_versions(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    status text NOT NULL CHECK(status IN ('candidate','active','superseded')),
    training_digest text NOT NULL CHECK(length(training_digest)=64),
    reference_sequences integer NOT NULL CHECK(reference_sequences>=0),
    means jsonb NOT NULL, variances jsonb NOT NULL, starts jsonb NOT NULL, transition_matrix jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX thermal_model_versions_one_active
    ON thermal_model_versions((1)) WHERE status='active';

ALTER TABLE thermal_decodes ADD COLUMN model_version_id bigint REFERENCES thermal_model_versions(id);
ALTER TABLE thermal_decodes ADD COLUMN valid boolean NOT NULL DEFAULT true;

CREATE TABLE thermal_model_reevaluations(model_version_id bigint NOT NULL REFERENCES thermal_model_versions(id),
    sweep_code text NOT NULL REFERENCES thermal_sweeps(code),
    stable_tail integer NOT NULL CHECK(stable_tail>=0),
    passed boolean NOT NULL,
    model jsonb NOT NULL,
    training_digest text NOT NULL CHECK(length(training_digest)=64),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(model_version_id,sweep_code));

ALTER TABLE guest_zone_releases ADD COLUMN stability_basis jsonb;
