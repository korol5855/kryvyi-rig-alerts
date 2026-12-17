CREATE TABLE IF NOT EXISTS site_visitors (
  visitor_id TEXT PRIMARY KEY NOT NULL,
  first_seen TEXT NOT NULL
);

INSERT OR IGNORE INTO push_meta (key, value)
VALUES ('site_unique_visitors', '0');
