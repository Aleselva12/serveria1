ALTER TABLE app_notifications ADD COLUMN push_target UUID,
    ADD COLUMN push_state TEXT NOT NULL DEFAULT 'pending',
    ADD COLUMN push_until TIMESTAMPTZ;
UPDATE app_notifications SET push_state='legacy' WHERE source='automation' AND pushed_at IS NOT NULL;
CREATE TABLE automation_push_attempts (
    notification_id UUID NOT NULL REFERENCES app_notifications(id) ON DELETE CASCADE,
    device_id UUID NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
    attempts INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'pending',
    retry_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(notification_id, device_id)
);
CREATE INDEX automation_push_due ON app_notifications(created_at)
    WHERE source='automation' AND dismissed_at IS NULL AND push_state IN ('pending','waiting','sending');
