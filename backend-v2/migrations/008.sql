-- Store the last selection per member and candidate set, never the conversation.
CREATE TABLE keeper_selections (
 home TEXT NOT NULL, uid TEXT NOT NULL, context TEXT NOT NULL,
 events TEXT NOT NULL CHECK(json_valid(events)),
 PRIMARY KEY(home,uid,context),
 FOREIGN KEY(home,uid) REFERENCES members(home,uid) ON DELETE CASCADE
);
