CREATE TABLE source_pages (
    source_id text PRIMARY KEY,
    original_filename text NOT NULL UNIQUE,
    capture_index integer NOT NULL UNIQUE CHECK (capture_index >= 0),
    sha256 text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    relative_path text,
    archive_member text,
    original_state text NOT NULL CHECK (original_state IN ('available', 'missing', 'not_provided')),
    source_class text NOT NULL,
    outcome text NOT NULL,
    eligible boolean NOT NULL,
    document_id text,
    metadata jsonb NOT NULL DEFAULT '{}',
    CHECK (archive_member IS NULL OR relative_path IS NOT NULL),
    CHECK ((original_state = 'not_provided') = (relative_path IS NULL)),
    CHECK (original_state <> 'available' OR sha256 IS NOT NULL)
);

CREATE TABLE document_groups (
    document_id text PRIMARY KEY,
    metadata jsonb NOT NULL DEFAULT '{}'
);

CREATE INDEX source_pages_document_idx ON source_pages (document_id, capture_index);

CREATE TABLE group_links (
    source_id text NOT NULL REFERENCES source_pages (source_id),
    related_source_id text,
    relation text NOT NULL,
    provisional boolean NOT NULL DEFAULT true,
    metadata jsonb NOT NULL DEFAULT '{}',
    UNIQUE NULLS NOT DISTINCT (source_id, related_source_id, relation, provisional),
    CHECK (related_source_id <> source_id),
    CHECK (provisional OR related_source_id IS NOT NULL)
);

CREATE INDEX group_links_related_idx ON group_links (related_source_id);

CREATE TABLE readings (
    reading_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source_pages (source_id),
    text text NOT NULL,
    page_confidence numeric,
    uncertainty jsonb NOT NULL DEFAULT '{}',
    is_primary boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (reading_id, source_id)
);

CREATE UNIQUE INDEX readings_primary_per_source_idx ON readings (source_id) WHERE is_primary;
CREATE INDEX readings_source_idx ON readings (source_id, reading_id);

CREATE TABLE identity_profiles (
    identity_id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    details jsonb NOT NULL,
    discrepancies jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (identity_id, revision)
);

CREATE TABLE source_reviews (
    review_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source_pages (source_id),
    reading_id text,
    status text NOT NULL,
    reviewer text,
    details jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reading_id, source_id) REFERENCES readings (reading_id, source_id)
);

CREATE INDEX source_reviews_source_idx ON source_reviews (source_id);

CREATE TABLE source_corrections (
    correction_id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    source_id text NOT NULL REFERENCES source_pages (source_id),
    reading_id text,
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (correction_id, revision),
    FOREIGN KEY (reading_id, source_id) REFERENCES readings (reading_id, source_id)
);

CREATE INDEX source_corrections_source_idx ON source_corrections (source_id);

CREATE TABLE assertions (
    assertion_id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    source_id text NOT NULL REFERENCES source_pages (source_id),
    reading_id text NOT NULL,
    kind text NOT NULL,
    concept text NOT NULL,
    subject text NOT NULL,
    status text NOT NULL,
    excerpt text NOT NULL,
    anchor jsonb NOT NULL,
    raw_value text,
    normalized_value numeric,
    raw_unit text,
    normalized_unit text,
    operator text,
    field_confidence numeric,
    verification text NOT NULL,
    event_key text,
    details jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (assertion_id, revision),
    FOREIGN KEY (reading_id, source_id) REFERENCES readings (reading_id, source_id),
    CHECK (field_confidence IS NULL OR field_confidence BETWEEN 0 AND 1)
);

CREATE INDEX assertions_source_idx ON assertions (source_id, reading_id);
CREATE INDEX assertions_current_idx ON assertions (assertion_id, revision DESC);

CREATE VIEW current_assertions AS
    SELECT DISTINCT ON (assertion_id) *
    FROM assertions
    ORDER BY assertion_id, revision DESC;

CREATE TABLE assertion_dates (
    assertion_id text NOT NULL,
    revision integer NOT NULL,
    date_index integer NOT NULL CHECK (date_index >= 0),
    role text NOT NULL,
    raw_date text,
    start_date date,
    end_date date,
    precision text NOT NULL,
    inference text,
    PRIMARY KEY (assertion_id, revision, date_index),
    FOREIGN KEY (assertion_id, revision) REFERENCES assertions (assertion_id, revision),
    CHECK ((start_date IS NULL) = (end_date IS NULL)),
    CHECK (start_date <= end_date)
);

CREATE TABLE concept_aliases (
    concept text NOT NULL,
    alias text NOT NULL,
    PRIMARY KEY (concept, alias)
);
