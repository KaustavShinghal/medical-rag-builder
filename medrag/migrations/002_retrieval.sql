CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE INDEX readings_fts_idx ON readings USING gin (to_tsvector('simple', text));
CREATE INDEX concept_aliases_lookup_idx ON concept_aliases (lower(alias), lower(concept));
CREATE INDEX assertions_exact_lookup_idx ON assertions (lower(subject), kind, lower(concept));
CREATE INDEX assertion_dates_lookup_idx ON assertion_dates
    (assertion_id, revision, role, start_date, end_date);

CREATE TABLE record_embeddings (
    reading_id text PRIMARY KEY REFERENCES readings (reading_id),
    model text NOT NULL CHECK (length(model) > 0),
    embedding vector(3072) NOT NULL,
    input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[a-f0-9]{64}$')
);
