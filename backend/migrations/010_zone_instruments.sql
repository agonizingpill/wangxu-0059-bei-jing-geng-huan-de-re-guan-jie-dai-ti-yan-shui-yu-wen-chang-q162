CREATE TABLE bath_zones(code text PRIMARY KEY, label text NOT NULL, partition_a text NOT NULL UNIQUE,
    partition_b text NOT NULL UNIQUE, CHECK(partition_a<>partition_b));
CREATE TABLE instrument_certificates(serial text PRIMARY KEY, tag text UNIQUE NOT NULL, correction float NOT NULL CHECK(abs(correction)<=.5),
    valid_until date NOT NULL, recorded_by text NOT NULL REFERENCES users(username));
