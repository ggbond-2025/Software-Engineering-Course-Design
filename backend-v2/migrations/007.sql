-- Keep every existing member's saved brightness when moving to multi-field presets.
CREATE TABLE keeper_presets (
 home TEXT NOT NULL, uid TEXT NOT NULL, device TEXT NOT NULL REFERENCES devices ON DELETE CASCADE,
 settings TEXT NOT NULL CHECK(json_valid(settings)),
 PRIMARY KEY(home,uid,device), FOREIGN KEY(home,uid) REFERENCES members(home,uid) ON DELETE CASCADE
);
INSERT INTO keeper_presets SELECT home,uid,device,json_object('brightness',brightness) FROM keeper_preferences;
DROP TABLE keeper_preferences;

ALTER TABLE keeper_members ADD COLUMN learning INTEGER NOT NULL DEFAULT 1;
ALTER TABLE keeper_members ADD COLUMN learned_after INTEGER NOT NULL DEFAULT 0;
ALTER TABLE keeper_choices ADD COLUMN label TEXT NOT NULL DEFAULT '历史组合建议';
ALTER TABLE keeper_choices ADD COLUMN targets TEXT NOT NULL DEFAULT '[]';

-- A paused interval never becomes training history, even after a clock rewind.
CREATE TABLE keeper_omitted (event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE);
CREATE TRIGGER keeper_paused AFTER INSERT ON events
 WHEN NEW.run IS NULL AND NEW.payload IS NOT NULL AND EXISTS (
    SELECT 1 FROM keeper_members k JOIN users u ON k.uid=u.id
    WHERE k.home=NEW.home AND u.username=NEW.actor AND k.learning=0
 )
 BEGIN
  INSERT INTO keeper_omitted VALUES(NEW.id);
 END;
