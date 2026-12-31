"""Durable action deadlines use the family clock. Only the scheduler releases them."""
from time import time

from devices import levels
from rules import Rule, evaluate
from station import PENDING, alive, linked, reason

WAITING = "等待延时"


def cancel(db, rid):
    db.execute("""UPDATE events SET result='规则已更改或暂停' WHERE result=? AND run IN
                  (SELECT id FROM runs WHERE rule=?)""",(WAITING,rid))


def schedule(db, event, ctx, rule, uid, device, seconds):
    db.execute("INSERT INTO delayed_actions VALUES(?,?,?,?,?,?,?)",
               (event, ctx.now + seconds, ctx.gen, rule.model_dump_json(),
                uid, device["hardware"], device["room"]))


def check(ctx, row):
    db = ctx.db
    if not row["enabled"] or row["spec"] != row["current"]:
        return "规则已更改或暂停"
    if row["generation"] != ctx.gen:
        return "家庭时间跳变，已跳过"
    did = row["device"]
    dev = linked(db, did)
    if not dev or dev["hardware"] != row["hardware"] or dev["room"] != row["room"]:
        return "设备或位置已变化"
    rule = Rule.model_validate_json(row["spec"])
    if row["uid"]:
        member = db.one("SELECT admin FROM members WHERE home=? AND uid=?", ctx.home, row["uid"])
        if not member:
            return "成员已移出"
        if not member["admin"]:
            if rule.kind=="time":
                return "创建人已失去管理权限"
            grants = levels(db, ctx.home, row["uid"])
            visible = {k: {"level": level} for k, level in grants.items() if level}
            if not rule.allowed(visible):
                return "授权已变化"
    if rule.kind!="manual" and ctx.watching and not db.one("SELECT 1 FROM keeper_allowed WHERE rule=?", row["rule"]):
        return "离家巡检，已暂停"
    if db.one("""SELECT id FROM events WHERE device=? AND id>? AND
              (payload IS NOT NULL OR actor='墙壁开关') AND result IN ('成功','处理中','等待延时','移动中')""",
              did, row["event"]):
        return "已有更新操作，已跳过"
    if ctx.now < row["due"]:
        return None
    if ctx.disputed and any(c.key=="people" for c in rule.operands()):
        return "人员状态待核实"
    event,ready,_ = evaluate(ctx,rule)
    if not ready or not event:
        return "条件已变化，已跳过"
    return reason(dev, alive(db)) or PENDING


def release(ctx):
    db = ctx.db
    for row in db.rows("""SELECT d.*,e.device,e.result,r.rule,s.enabled,s.spec AS current
            FROM delayed_actions d JOIN events e ON e.id=d.event JOIN runs r ON r.id=e.run
            LEFT JOIN rules s ON s.id=r.rule AND s.home=e.home WHERE e.home=? ORDER BY d.event""",ctx.home):
        if row["result"] == WAITING:
            status = check(ctx, row)
            if status is None:
                continue
            db.execute("UPDATE events SET result=?,created=?,stamp=? WHERE id=?",
                       (status,time(),ctx.now,row["event"]))
        db.execute("DELETE FROM delayed_actions WHERE event=?", (row["event"],))
