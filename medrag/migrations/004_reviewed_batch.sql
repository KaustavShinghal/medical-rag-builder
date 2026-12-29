CREATE TABLE compact_batch_reviews (
    review_sha256 text PRIMARY KEY CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    plan_id text NOT NULL,
    invocation_id text NOT NULL,
    wave_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX compact_batch_reviews_invocation_idx ON compact_batch_reviews (invocation_id);

CREATE TABLE compact_batch_review_requests (
    review_sha256 text NOT NULL REFERENCES compact_batch_reviews (review_sha256),
    request_key text NOT NULL,
    attempt integer NOT NULL CHECK (attempt > 0),
    source_id text NOT NULL,
    reading_id text NOT NULL,
    receipt_sha256 text CHECK (receipt_sha256 ~ '^[0-9a-f]{64}$'),
    request_body_sha256 text NOT NULL CHECK (request_body_sha256 ~ '^[0-9a-f]{64}$'),
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    reading_sha256 text NOT NULL CHECK (reading_sha256 ~ '^[0-9a-f]{64}$'),
    provider_outcome text NOT NULL,
    disposition text NOT NULL CHECK (disposition IN (
        'accepted_subset', 'valid_abstention', 'justified_gap', 'withheld',
        'unsupported', 'malformed', 'truncated', 'unknown', 'assertion_conflict'
    )),
    review_id text,
    review_method text,
    reason_codes text[] NOT NULL,
    allowed_candidate_sha256 text[] NOT NULL,
    PRIMARY KEY (review_sha256, request_key, attempt),
    FOREIGN KEY (reading_id, source_id) REFERENCES readings (reading_id, source_id)
);
