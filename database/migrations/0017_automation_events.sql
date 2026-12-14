-- Only sources without their own durable history. Never store mail bodies here.
CREATE TABLE automation_events (
    event_type text NOT NULL,
    event_id text NOT NULL,
    occurred_at timestamptz NOT NULL,
    details jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (event_type, event_id)
);
CREATE INDEX automation_events_time ON automation_events(occurred_at);
CREATE INDEX automation_domain_time ON domain_events(timestamp) WHERE type='run.committed';
CREATE INDEX automation_attachment_time ON chat_attachments(created_at);
CREATE INDEX automation_audio_time ON audio_records(created_at);
