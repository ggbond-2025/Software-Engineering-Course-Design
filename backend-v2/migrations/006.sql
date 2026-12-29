CREATE TABLE demo_homes (
 phase TEXT PRIMARY KEY,
 home TEXT UNIQUE NOT NULL REFERENCES homes ON DELETE CASCADE
);
INSERT INTO demo_homes
 SELECT 'phase4',id FROM homes WHERE demo=1 AND name='晴川里' ORDER BY created LIMIT 1;
INSERT INTO demo_homes
 SELECT 'phase5',id FROM homes WHERE demo=1 AND name='栖霞庭' ORDER BY created LIMIT 1;
