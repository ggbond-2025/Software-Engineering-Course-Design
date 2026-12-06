-- The application creates the built-in accounts before loading this demo data.
INSERT INTO houses (houseId, name) VALUES
    ('home', '我的家'),
    ('copy', '验收副本'),
    ('other', '另一住宅');

INSERT INTO rooms (houseId, roomId, name)
SELECT houses.houseId, seed.roomId, seed.name
FROM houses CROSS JOIN (
    SELECT 'kids' AS roomId, '儿童房' AS name, 1 AS position
    UNION ALL SELECT 'living', '客厅', 2
) AS seed
ORDER BY houses.rowid, seed.position;

INSERT INTO living_rooms (houseId, roomId)
SELECT houseId, roomId FROM rooms WHERE roomId = 'living' ORDER BY rowid;

INSERT INTO memberships (username, houseId, role) VALUES
    ('admin', 'home', 'admin'),
    ('admin', 'copy', 'admin'),
    ('member', 'home', 'member'),
    ('other', 'other', 'admin');
