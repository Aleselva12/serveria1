CREATE TABLE server_samples (
    sampled_at TIMESTAMPTZ PRIMARY KEY,
    data JSONB NOT NULL
);
CREATE TABLE visible_model_output (
    run_id UUID PRIMARY KEY REFERENCES runtime_runs(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
    saved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    spans JSONB NOT NULL
);
CREATE INDEX visible_model_output_saved ON visible_model_output(saved_at);
