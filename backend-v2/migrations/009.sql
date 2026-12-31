CREATE TABLE IF NOT EXISTS demo_homes (
 phase TEXT PRIMARY KEY,
 home TEXT UNIQUE NOT NULL REFERENCES homes ON DELETE CASCADE
);
INSERT OR IGNORE INTO demo_homes
 SELECT 'phase4',id FROM homes WHERE demo=1 AND name='晴川里' ORDER BY created LIMIT 1;
INSERT OR IGNORE INTO demo_homes
 SELECT 'phase5',id FROM homes WHERE demo=1 AND name='栖霞庭' ORDER BY created LIMIT 1;
UPDATE homes SET name='梧桐小屋3-201' WHERE demo=1 AND name='梧桐小屋';
UPDATE homes SET name='湖滨公寓6-1203' WHERE demo=1 AND name='湖滨公寓';
UPDATE homes SET name='晴川里11-402' WHERE demo=1 AND name='晴川里';
UPDATE homes SET name='栖霞庭8-1602' WHERE demo=1 AND name='栖霞庭';
UPDATE homes SET name='梧桐小屋 3-201' WHERE demo=1 AND name='梧桐小屋3-201';
UPDATE homes SET name='湖滨公寓 6-1203' WHERE demo=1 AND name='湖滨公寓6-1203';
UPDATE homes SET name='晴川里 11-402' WHERE demo=1 AND name='晴川里11-402';
UPDATE homes SET name='栖霞庭 8-1602' WHERE demo=1 AND name='栖霞庭8-1602';
