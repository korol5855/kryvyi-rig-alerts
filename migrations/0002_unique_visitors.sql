CREATE TABLE IF NOT EXISTS site_visitors (
  visitor_id TEXT PRIMARY KEY NOT NULL,
  first_seen TEXT NOT NULL
);

INSERT OR IGNORE INTO push_meta (key, value)
VALUES ('site_unique_visitors', '0');

CREATE TRIGGER IF NOT EXISTS trg_site_visitors_increment
AFTER INSERT ON site_visitors
BEGIN
  INSERT INTO push_meta (key, value)
  VALUES ('site_unique_visitors', '1')
  ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1;
END;
