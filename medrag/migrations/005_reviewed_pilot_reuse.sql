ALTER TABLE compact_batch_reviews
    ALTER COLUMN wave_id DROP NOT NULL,
    ADD COLUMN origin_pilot_plan_id text,
    ADD COLUMN production_gate_sha256 text CHECK (production_gate_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT compact_batch_review_origin_check CHECK (
        (wave_id IS NOT NULL AND origin_pilot_plan_id IS NULL AND production_gate_sha256 IS NULL)
        OR
        (wave_id IS NULL AND origin_pilot_plan_id IS NOT NULL AND production_gate_sha256 IS NOT NULL
         AND origin_pilot_plan_id <> plan_id)
    );

CREATE INDEX compact_batch_reviews_reused_pilot_idx
    ON compact_batch_reviews (plan_id, origin_pilot_plan_id, invocation_id)
    WHERE origin_pilot_plan_id IS NOT NULL;
