CREATE TABLE record_embedding_chunks (
    reading_id text NOT NULL REFERENCES readings (reading_id),
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end > char_start),
    model text NOT NULL CHECK (length(model) > 0),
    embedding vector(3072) NOT NULL,
    input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[a-f0-9]{64}$'),
    PRIMARY KEY (reading_id, char_start, char_end, model)
);

CREATE INDEX embedding_chunks_model_reading_idx ON record_embedding_chunks (model, reading_id);
