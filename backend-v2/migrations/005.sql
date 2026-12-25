CREATE TABLE floor_plans (
    home TEXT PRIMARY KEY REFERENCES homes ON DELETE CASCADE,
    revision TEXT NOT NULL,
    document TEXT NOT NULL
);
