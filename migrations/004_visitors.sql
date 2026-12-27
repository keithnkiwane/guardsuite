CREATE TABLE IF NOT EXISTS visitors (
  email TEXT PRIMARY KEY,
  company_name TEXT NOT NULL DEFAULT '',
  first_sign_in_at TEXT NOT NULL,
  last_active_at TEXT NOT NULL,
  sign_in_count INTEGER NOT NULL DEFAULT 0
);
