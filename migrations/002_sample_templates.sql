CREATE TABLE IF NOT EXISTS sample_templates (
  name TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
