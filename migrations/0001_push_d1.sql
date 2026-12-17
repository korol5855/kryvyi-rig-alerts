CREATE TABLE IF NOT EXISTS push_subscriptions (
  id TEXT PRIMARY KEY NOT NULL,
  group_id TEXT NOT NULL,
  subscription_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_group
  ON push_subscriptions(group_id);

CREATE TABLE IF NOT EXISTS push_notification_sends (
  marker TEXT PRIMARY KEY NOT NULL,
  sent_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_notification_sends_sent_at
  ON push_notification_sends(sent_at);

CREATE TABLE IF NOT EXISTS push_meta (
  key TEXT PRIMARY KEY NOT NULL,
  value TEXT NOT NULL
);
