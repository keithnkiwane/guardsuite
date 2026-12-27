CREATE TABLE IF NOT EXISTS rate_hits (
  key TEXT NOT NULL,
  hit_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rate_hits_key ON rate_hits (key, hit_at);
