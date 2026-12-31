"""Run one household against one consistent snapshot per transaction."""
import json
import logging
from datetime import datetime
from time import time

import devices
import delayed
import climate
import guard_state
from catalog import describe
from db import ident
from environment import clock, zone
from rules import Rule, Action, evaluate
from station import PENDING, log, linked, reason, alive


class Context:
    def __init__(self, db, home, view=None):
        self.db,self.home=db,home
        if view is None:
            view=dict(houseId=home,role="owner",uid="")
            devices.populate(db,view)
        self.devices={d["id"]:d for d in view["devices"]}
        self.watching = bool(db.one("SELECT 1 FROM keeper_watch WHERE home=?", home))
        at_home = bool(db.one("SELECT 1 FROM keeper_members WHERE home=? AND presence='在家'", home))
        people = next((d["values"].get("people") for d in self.devices.values() if d["kind"]=="people"), None)
        self.disputed = guard_state.conflict(people, self.watching, at_home)
        self.rooms={r["id"]:r["name"] for r in db.rows("SELECT * FROM rooms WHERE home=?",home)}
        self.env=view["environment"]
        c=clock(db,home)
        self.now,self.gen=c["stamp"],c["generation"]
        h=db.one("SELECT mode,zone FROM homes WHERE id=?",home)
        self.mode,self.tz=h["mode"],zone(h["zone"])
        self.outdoor=c["outdoor"]
        self.month=datetime.fromtimestamp(self.now,self.tz).month
        self.view=dict(home=h,clock=c,environment=self.env)
        self.manual={e["device"]:e for e in db.rows("""SELECT e.device,e.id,e.stamp FROM events e
            LEFT JOIN runs r ON e.run=r.id WHERE e.home=? AND (e.payload IS NOT NULL OR e.actor='墙壁开关')
            AND (e.run IS NULL OR r.actor!='自动化') AND e.result IN ('成功','处理中','移动中') ORDER BY e.id""",home)}

    def read(self,source,key):
        if source=="home":
            return self.mode
        if source in self.rooms:
            return self.env.get(source,{}).get(key,{}).get("value")
        d=self.devices.get(source)
        if d and not d["issue"]:
            return d["values"].get(key)

    def label(self,source):
        return "家庭" if source=="home" else self.rooms.get(source) or self.devices.get(source,{}).get("name","已移除")

    def alerts(self):
        issues=[]
        for d in self.devices.values():
            for key in ("contact","open","locked"):
                if key not in d["keys"]:
                    continue
                v=self.read(d["id"],key)
                if v is None or v!=(key=="locked"):
                    issues.append(d["name"]+(" · 无法确认" if v is None else " · 未锁" if key=="locked" else " · 未关"))
        return issues


def record(ctx,rid,r,summary,checks,actor="自动化",actions=(),mode=None,blocked=None,uid=None):
    db=ctx.db
    details={"checks":checks,"targets":r.targets(),"issues":[]}
    run=db.execute("""INSERT INTO runs(home,rule,name,actor,stamp,summary) VALUES(?,?,?,?,?,?)""",
                   (ctx.home,rid,r.name,actor,ctx.now,summary)).lastrowid
    for a in actions:
        d=ctx.devices.get(a.device)
        if not d:
            details["issues"].append("目标设备已移除")
            continue
        dev=linked(db,a.device)
        result=(blocked or {}).get(a.device) or reason(dev,alive(db)) or PENDING
        queued=a.delay and result==PENDING
        text=describe(a.values)+(f" · 延时 {a.delay} 秒" if queued else "")
        eid=log(db,dev,actor,text,delayed.WAITING if queued else result,ident(),json.dumps(a.values))
        if queued:
            delayed.schedule(db,eid,ctx,r,uid,dev,a.delay)
        db.execute("UPDATE events SET run=? WHERE id=?",(run,eid))
    if mode:
        if (blocked or {}).get("home"):
            details["issues"].append(blocked["home"])
        elif ctx.mode=="度假" and actor=="自动化" and mode!="度假":
            details["issues"].append("度假中 · 已保留原模式，请确认人员变化")
        else:
            db.execute("UPDATE homes SET mode=? WHERE id=?",(mode,ctx.home))
            checks.append("家庭模式 → "+mode)
    db.execute("UPDATE runs SET detail=? WHERE id=?",(json.dumps(details,ensure_ascii=False),run))
    return run


def due(ctx,r,s):
    """Track a monotone watermark as well as the last local date (DST overlap)."""
    now=ctx.now
    prev=s.get("water",now)
    s["water"]=max(prev,now)
    if r.countdown:
        target=s.setdefault("due",now+r.countdown)
        return prev<target<=now
    for minute in range(int(prev//60)+1,int(now//60)+1):
        date=datetime.fromtimestamp(minute*60,ctx.tz)
        day=date.date().isoformat()
        if date.strftime("%H:%M")==r.at and day>s.get("day","") and (
                r.date==day if r.date else date.weekday() in r.days):
            s["day"]=day
            return True
    return False


def overrides(ctx,r,s,active):
    held=s.setdefault("held",{})
    if active is False and r.takeover=="clear":
        held.clear()
    for target in r.targets():
        e=ctx.manual.get(target)
        if not e:
            continue
        seen=s.setdefault("seen",{})
        if e["id"]>seen.get(target,s["baseline"]):
            seen[target]=e["id"]
            if r.takeover=="hour" or active is not False:
                held[target]=e["stamp"]+3600 if r.takeover=="hour" else None
                if r.ac==target:
                    s.pop("cycle",None)
        if held.get(target) is not None and ctx.now>=held[target]:
            held.pop(target)
            s.pop("heldReport",None)
    return held


def comfort(ctx,r,s,ready,checks,temp=None):
    t=ctx.read(r.sensor,"air") if temp is None else temp
    cycle=s.get("cycle")
    checks.append(f"{ctx.label(r.sensor)} · 室温 {t if t is not None else '未知'} · 舒适区 {r.low}–{r.high}℃")
    if ready is None or t is None:
        checks.append("缺少有效读数，暂停调节")
        return []
    if cycle:
        # Keep the start target for the whole cycle, even as readings change.
        target=s.get("cycleTarget") or ctx.devices[r.ac]["values"].get("target") or (r.low+r.high)//2
        if not ready or (t<=target if cycle=="制冷" else t>=target):
            checks.append(f"达到本轮目标 {target}℃ 或控制条件已解除")
            return [Action(device=r.ac,values={"power":False})]
    elif ready:
        room=ctx.devices.get(r.sensor,{}).get("room",r.sensor)
        values,note=climate.automatic(ctx.month,t,ctx.outdoor,ctx.read(room,"humidity"),
                                       r.low,r.high,r.seasonal)
        checks.append(note)
        if values:
            return [Action(device=r.ac,values=values)]
    return []


def initialize(ctx,r,s):
    last=max([e["id"] for e in ctx.manual.values()],default=0)
    s.update(gen=ctx.gen,baseline=last,water=max(s.get("water",0),ctx.now))
    if r.countdown:
        s.setdefault("due",ctx.now+r.countdown)


def countdown_issue(db,home,state):
    uid=state.get("scheduledBy")
    if uid and not db.one("SELECT 1 FROM members WHERE home=? AND uid=? AND admin=1",home,uid):
        return "创建人已失去管理权限"
    for did,binding in state.get("bindings",{}).items():
        d=linked(db,did)
        if not d or d["home"]!=home or [d["hardware"],d["room"]]!=binding:
            return "设备绑定或房间已变化"
    return ""


def plan(ctx,rid,r,s):
    now=ctx.now
    initializing="gen" not in s
    jumped=s.get("gen")!=ctx.gen
    if jumped:
        for k in ("since","waiting","prev","event","active","held","heldReport","seen"):
            s.pop(k,None)
        initialize(ctx,r,s)
    event,ready,checks=evaluate(ctx,r)
    if r.kind!="guard" and ctx.disputed and any(c.key=="people" for c in r.operands()):
        s.pop("waiting",None)
        s.pop("since",None)
        if r.kind=="time":
            due(ctx,r,s)
        return
    prev=s.get("prev")
    edge=s.get("event") is False and event is True
    s["prev"]=ready
    # Retain the last known edge through outages so an actual return is still seen.
    if event is not None or r.kind!="event" or r.trigger.key!="people":
        s["event"]=event
    active=event if r.trigger else ready
    if r.kind=="comfort" and r.takeover=="clear":
        temp=ctx.read(r.sensor,"air")
        if temp is not None and r.low<=temp<=r.high:
            active=False
    held=overrides(ctx,r,s,active)
    actions=r.actions
    title="条件满足"
    if r.kind=="time" or r.kind=="event":
        if r.trigger and r.trigger.key=="people" and not event and "waiting" in s:
            s.pop("waiting")
            record(ctx,rid,r,"人员状态已变，已跳过",checks)
            return
        fired=due(ctx,r,s) if r.kind=="time" else edge
        if fired:
            if s.pop("skip",False):
                record(ctx,rid,r,"已跳过下一次",checks)
                return
            s["waiting"]=now+r.wait
        if "waiting" not in s:
            return
        if now>s["waiting"] or not ready:
            if now<s["waiting"]:
                return
            s.pop("waiting")
            record(ctx,rid,r,"等待超时" if r.wait else "条件未满足，已跳过",checks)
            return
        s.pop("waiting")
        title="计划到时" if r.kind=="time" else "事件发生"
        if r.kind=="time":
            checks.insert(0,"倒计时结束" if r.countdown else "家庭时间 "+r.at)
            if r.countdown and (issue:=countdown_issue(ctx.db,ctx.home,s)):
                record(ctx,rid,r,issue+"，已跳过",checks)
                return
        if r.trigger and r.trigger.key=="people" and ctx.mode=="度假":
            record(ctx,rid,r,"度假期间人员变化，已提醒",checks)
            return
    elif r.kind=="when":
        if ready is not True:
            s.pop("since",None)
            return
        if prev is False or (r.hold and jumped):
            s["since"]=now
        if "since" not in s or now-s["since"]<r.hold:
            return
        s.pop("since")
        if r.hold:
            checks.append(f"已持续 {r.hold} 秒")
    elif r.kind=="guard":
        guard_state.restore_legacy(ctx.db,rid,s)
        change=guard_state.transition(s,event,ctx.disputed,now,time())
        if change and not initializing:
            record(ctx,rid,r,change,checks)
        if ctx.disputed or event is not True:
            return
        if "guard" not in s and now-s["since"]<guard_state.CONFIRM_SECONDS:
            return
        issues=ctx.alerts()
        if "guard" in s:
            if issues!=s["guard"]:
                s["guard"]=issues
                record(ctx,rid,r,"守护提醒" if issues else "守护异常已解除",checks+issues)
            return
        s.update(guard=issues,startedAt=now)
        s.pop("endedAt",None)
        if ctx.watching:
            retained={row["device"] for row in ctx.db.rows("SELECT device,event FROM keeper_keep WHERE home=?",ctx.home)
                      if row["device"] in ctx.devices and row["event"]==(ctx.devices[row["device"]]["last"] or {}).get("id",0)}
            actions=[a for a in actions if a.device not in retained]
        targets={a.device for a in actions}
        kept=[d["name"] for d in ctx.devices.values()
              if "power" in d["keys"] and d["id"] not in targets]
        checks+=["全屋连续 3 分钟无人",*issues,"门锁仅检查，不操作"]
        if kept:
            checks.append("保留设备 · "+"、".join(kept))
        title="守护开始"+(" · 请检查门窗" if issues else "")
    elif r.kind=="comfort":
        actions=comfort(ctx,r,s,ready,checks)
        if not actions:
            s.pop("heldReport",None)
            s.pop("conflict",None)
            return
        if s.get("conflict") or held and s.get("heldReport"):
            return
        if ctx.devices[r.ac]["last"] and ctx.devices[r.ac]["last"]["result"]==PENDING:
            return
        if time()-s.get("retry",0)<2:
            return
        title="调至舒适区" if actions[0].values["power"] else "结束调节"
    else:
        return
    if r.kind in ("event","when") and time()-s.get("last",0)<2:
        record(ctx,rid,r,"防止循环 · 本轮已跳过",checks)
        return
    s["last"]=time()
    return (rid,r,s,title,checks,actions,{k:"人工接管" for k in held})


def dispatch(ctx,jobs):
    # One decision per device. Resolve all candidates before writing any command.
    groups={}
    for rid,r,s,title,checks,actions,blocked in jobs:
        for key,value in [(a.device,a.values) for a in actions]+([("home",r.mode)] if r.mode else []):
            if key not in blocked:
                groups.setdefault(key,[]).append((r.priority,value,blocked))
    for key,group in groups.items():
        top=max(p for p,_,_ in group)
        tied=[v for p,v,_ in group if p==top]
        for priority,values,blocked in group:
            if priority<top:
                blocked[key]="更高优先级已接管"
            elif any(v!=values for v in tied):
                blocked[key]="同级冲突 · 保留原状态"
            elif len(tied)>1:
                tied.pop()
                blocked[key]="同一动作已合并"
    for rid,r,s,title,checks,actions,blocked in jobs:
        run=record(ctx,rid,r,title,checks,actions=actions,mode=r.mode,blocked=blocked,uid=s.get("scheduledBy"))
        if r.kind=="comfort":
            s["conflict"]=blocked.get(r.ac,"").startswith(("同级","更高"))
            s["heldReport"]=bool(blocked)
            s["retry"]=time()
            if not blocked:
                s["pending"]=run


def tick(ctx):
    jobs=[]
    states=[]
    for row in ctx.db.rows("SELECT * FROM rules WHERE home=? AND enabled=1",ctx.home):
        rid=row["id"]
        r=Rule.model_validate_json(row["spec"])
        if r.kind=="manual":
            continue
        s=json.loads(row["runtime"])
        if any(k not in ctx.devices for k in r.targets()):
            ctx.db.execute("UPDATE rules SET enabled=0 WHERE id=?",(rid,))
            record(ctx,rid,r,"目标已移除，规则暂停",[])
            continue
        if "pending" in s:
            e=ctx.db.one("SELECT result,payload FROM events WHERE run=?",s["pending"])
            if e and e["result"]==PENDING:
                continue
            if e and e["result"]=="成功":
                payload=json.loads(e["payload"])
                s["cycle"]=payload.get("acMode")
                s["cycleTarget"]=payload.get("target")
            else:
                s["retry"]=time()+28
            s.pop("pending")
        job=plan(ctx,rid,r,s)
        if ctx.watching and r.kind in ("time","event","when") and (job or "waiting" in s) and not ctx.db.one(
                "SELECT 1 FROM keeper_allowed WHERE rule=?", rid):
            s.pop("waiting",None)
            record(ctx,rid,r,"离家巡检 · 已跳过本轮",["未列入离家期间允许执行的规则，归家不补发"])
        elif job:
            jobs.append(job)
        states.append((rid,s,row["runtime"]))
    dispatch(ctx,jobs)
    for rid,s,before in states:
        data=json.dumps(s)
        if data!=before:
            ctx.db.execute("UPDATE rules SET runtime=? WHERE id=?",(data,rid))


def advance(db):
    for row in db.rows("""SELECT DISTINCT home FROM rules WHERE enabled=1
            UNION SELECT e.home FROM delayed_actions d JOIN events e ON e.id=d.event"""):
        db.execute("SAVEPOINT household")
        try:
            ctx=Context(db,row["home"])
            tick(ctx)
            delayed.release(ctx)
        except Exception:
            db.execute("ROLLBACK TO household")
            logging.exception("家庭规则调度失败")
        finally:
            db.execute("RELEASE household")
