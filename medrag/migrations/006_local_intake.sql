CREATE TABLE public.local_intake_receipts (
    manifest_sha256 text PRIMARY KEY CHECK (manifest_sha256 ~ '^[a-f0-9]{64}$'),
    approval_sha256 text NOT NULL CHECK (approval_sha256 ~ '^[a-f0-9]{64}$'),
    receipt jsonb NOT NULL CHECK (jsonb_typeof(receipt) = 'object'),
    published_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
