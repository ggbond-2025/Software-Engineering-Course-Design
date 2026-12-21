ALTER TABLE devices ADD COLUMN kind TEXT NOT NULL DEFAULT 'lamp';
ALTER TABLE devices ADD COLUMN image TEXT NOT NULL DEFAULT '';
ALTER TABLE hardware ADD COLUMN kind TEXT NOT NULL DEFAULT 'lamp';
ALTER TABLE hardware ADD COLUMN state TEXT NOT NULL DEFAULT '{}';
UPDATE hardware SET state=json_object('power',json(iif(power,'true','false')),'brightness',brightness,'kelvin',temperature);
UPDATE homes SET mode='夜晚' WHERE mode='睡眠';
UPDATE events SET result='已取消' WHERE result='处理中';
ALTER TABLE events ADD COLUMN stamp REAL;
UPDATE events SET stamp=created;
CREATE TABLE simulation(home TEXT PRIMARY KEY REFERENCES homes ON DELETE CASCADE,
  stamp REAL, wall REAL, speed INTEGER, generation INTEGER, weather TEXT, outdoor REAL, humidity REAL, people INTEGER);
CREATE TABLE climate(room TEXT PRIMARY KEY REFERENCES rooms ON DELETE CASCADE, air REAL, humidity REAL);
CREATE TABLE samples(id INTEGER PRIMARY KEY, home TEXT REFERENCES homes ON DELETE CASCADE,
 device TEXT REFERENCES devices ON DELETE CASCADE, room TEXT, stamp REAL, wall REAL, readings TEXT);
CREATE INDEX samples_by_device ON samples(device,id DESC);
CREATE INDEX samples_by_room ON samples(home,room,id DESC);
