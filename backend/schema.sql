CREATE TABLE IF NOT EXISTS cache (
    provider TEXT NOT NULL, query_key TEXT NOT NULL, payload TEXT NOT NULL,
    expires REAL NOT NULL, PRIMARY KEY(provider, query_key)
);