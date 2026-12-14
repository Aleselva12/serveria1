CREATE TABLE automation_memory_reviews (
    run_id UUID NOT NULL,
    node_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    card_id UUID UNIQUE REFERENCES memory_cards(id),
    PRIMARY KEY (run_id, node_id)
);
-- A NULL card_id records a rejection. Approvals and cards commit together.
