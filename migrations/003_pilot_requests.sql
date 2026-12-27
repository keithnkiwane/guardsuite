CREATE TABLE IF NOT EXISTS pilot_requests (
  id TEXT PRIMARY KEY,
  company_id TEXT NOT NULL,
  invoice_number TEXT NOT NULL UNIQUE,
  company_name TEXT NOT NULL,
  contact_name TEXT NOT NULL,
  work_email TEXT NOT NULL,
  tier TEXT NOT NULL,
  engine TEXT NOT NULL,
  amount_usd INTEGER NOT NULL,
  payment_method TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pilot_requests_company ON pilot_requests (company_id, created_at);
