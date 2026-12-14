import time


def record(db, house, user, category, detail, status="ok", device=None, link=None):
    db.execute("""INSERT INTO household_events(houseId,at,username,category,detail,status,deviceId,link)
                  VALUES (?,?,?,?,?,?,?,?)""", (house, time.time(), user, category, detail, status, device, link))


FEED = """
WITH feed(id,houseId,at,username,category,deviceId,source,detail,status,requested,confirmed,previous) AS (
 SELECT 'e'||id,houseId,at,username,category,deviceId,NULL,detail,status,NULL,NULL,NULL
 FROM household_events WHERE houseId=:house
 UNION ALL
 SELECT 'c'||c.id,c.houseId,c.created,c.username,'command',c.deviceId,c.source,
    COALESCE(a.failure,CASE c.status WHEN 'failed' THEN '设备拒绝执行' WHEN 'timeout' THEN '未收到有效回执'
       WHEN 'denied' THEN '下发前已拦截' ELSE '设备控制' END),c.status,c.data,c.confirmedValues,
    (SELECT state FROM state_logs s WHERE s.houseId=c.houseId AND s.deviceId=c.deviceId AND s.at<=c.created
       ORDER BY s.at DESC,s.id DESC LIMIT 1)
 FROM commands c LEFT JOIN scene_actions a ON a.commandId=c.id WHERE c.houseId=:house
 UNION ALL
 SELECT 's'||s.id,s.houseId,s.at,c.username,'state',s.deviceId,s.source,'设备回报','ok',NULL,s.state,NULL
 FROM state_logs s LEFT JOIN commands c ON c.id=s.commandId WHERE s.houseId=:house
 UNION ALL
 SELECT 'r'||r.id,r.houseId,r.created,r.username,'scene',NULL,r.source,
    COALESCE(json_extract(r.definition,'$.name'),sc.name)||CASE WHEN :admin THEN COALESCE(' · '||json_extract(r.rejection,'$.message'),'') ELSE '' END,
    CASE WHEN r.rejection IS NOT NULL THEN 'denied'
         WHEN EXISTS(SELECT 1 FROM scene_actions a WHERE a.runId=r.id AND a.status IN ('pending','waiting','sent')) THEN 'pending'
         WHEN NOT EXISTS(SELECT 1 FROM scene_actions a WHERE a.runId=r.id AND a.status<>'ok') THEN 'success'
         WHEN EXISTS(SELECT 1 FROM scene_actions a WHERE a.runId=r.id AND a.status='ok') THEN 'partial'
         ELSE 'incomplete' END,NULL,NULL,NULL
 FROM scene_runs r JOIN scenes sc ON sc.id=r.sceneId WHERE r.houseId=:house
 UNION ALL
 SELECT 'a'||a.id,r.houseId,
    COALESCE(a.resultAt,a.timeoutAt,MIN(a.due,r.firstFinishedAt),r.created,a.due),
    r.username,'scene',a.deviceId,r.source,
    COALESCE(json_extract(r.definition,'$.name'),'场景动作')||' · '||COALESCE(a.failure,a.reason,'动作未执行'),
    a.status,NULL,NULL,NULL FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
 WHERE r.houseId=:house AND a.status IN ('denied','skipped','failed','timeout')
 UNION ALL
 SELECT 'd'||e.id,e.houseId,e.at,c.username,'automation',e.deviceId,'environment',e.reason,
    COALESCE(c.status,'skipped'),json_extract(e.context,'$.changes'),NULL,NULL
 FROM environment_decisions e LEFT JOIN commands c ON c.id=e.commandId WHERE e.houseId=:house
 UNION ALL
 SELECT 'g'||g.id,g.houseId,g.at,c.username,'guard',g.deviceId,'guard',g.reason,
    CASE WHEN g.solvedAt IS NOT NULL THEN 'ok' ELSE COALESCE(c.status,'pending') END,NULL,NULL,NULL
 FROM guard_events g LEFT JOIN commands c ON c.id=g.commandId WHERE g.houseId=:house
)
SELECT feed.*,f.name deviceName,f.roomId,rooms.name roomName FROM feed
LEFT JOIN devices d ON d.houseId=feed.houseId AND d.deviceId=feed.deviceId
LEFT JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
LEFT JOIN rooms ON rooms.roomId=f.roomId AND rooms.houseId=f.houseId
WHERE (:admin OR (feed.username=:user AND feed.category IN ('command','plan','scene','guard')))
 AND (:category='' OR feed.category=:category) AND (:actor='' OR feed.username=:actor)
 AND (:device='' OR feed.deviceId=:device) AND (:room='' OR f.roomId=:room)
 AND (:source='' OR feed.source=:source)
 AND (:status='' OR feed.status=:status) AND (:since IS NULL OR feed.at>=:since)
 AND (:until IS NULL OR feed.at<:until)
ORDER BY feed.at DESC,feed.id DESC
"""


def briefing_read(db, house, user):
    return db.execute(
        'SELECT seenAt FROM briefing_reads WHERE houseId=? AND username=?',
        (house, user),
    ).fetchone()


def mark_read(db, house, user, cutoff):
    return db.execute(
        '''INSERT INTO briefing_reads(houseId,username,seenAt) VALUES(?,?,?)
        ON CONFLICT(houseId,username) DO UPDATE SET seenAt=max(seenAt, excluded.seenAt)''',
        (house, user, cutoff),
    )


def feed(db, filters):
    return db.execute(
        FEED,
        filters,
    )


def action_run(db, action):
    return db.execute(
        'SELECT runId FROM scene_actions WHERE id=?',
        (action,),
    ).fetchone()


def run_scene(db, run, house):
    return db.execute(
        'SELECT sceneId FROM scene_runs WHERE id=? AND houseId=?',
        (run, house),
    ).fetchone()
