"""Virtual time and room physics. Only gateway samples are exposed to the App."""
import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from statistics import median
from time import time
from catalog import CAPS, LIGHTS, save_state


def zone(name):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8 if name=="Asia/Shanghai" else 0))


def clock(db, home):
    return db.one("SELECT * FROM simulation WHERE home=?", home) or dict(
        home=home,stamp=time(),wall=time(),speed=1,generation=0,weather="晴",outdoor=30,humidity=60,people=0)


def setup(db):
    now=time()
    db.execute("""INSERT OR IGNORE INTO simulation
        SELECT id,?,?,1,0,'晴',30,60,0 FROM homes""",(now,now))
    db.execute("INSERT OR IGNORE INTO climate SELECT id,26,55 FROM rooms")


def advance(db):
    setup(db)
    wall=time()
    for c in db.rows("SELECT * FROM simulation"):
        delta=wall-c["wall"]
        # Real-time clocks share a single timestamp with the gateway. Offsets set
        # by the simulator, accelerated clocks and paused clocks remain independent.
        realtime = c["speed"] == 1 and c["stamp"] == c["wall"]
        resync = realtime and (delta >= 5 or delta < 0)
        if delta < .45 and not resync:
            continue
        dt=delta*c["speed"] if 0 <= delta < 5 else 0
        stamp=wall if realtime else c["stamp"]+dt
        # A gap is a time jump, not an interval of missed commands to replay.
        db.execute("UPDATE simulation SET stamp=?,wall=?,generation=generation+? WHERE home=?",
                   (stamp,wall,int(resync),c["home"]))
        rows=db.rows("""SELECT d.id,d.room,d.kind,d.hardware,l.state,l.fault,g.online
             FROM devices d JOIN hardware l ON d.hardware=l.id JOIN gateways g ON l.gateway=g.id
             WHERE d.home=? AND d.removed=0""",c["home"])
        for d in rows:
            d["s"]=json.loads(d["state"])
        for room in db.rows("""SELECT c.* FROM climate c JOIN rooms r ON c.room=r.id WHERE r.home=?""",c["home"]):
            group=[d for d in rows if d["room"]==room["room"]]
            air,rh=room["air"],room["humidity"]
            for d in group:
                s=d["s"]
                if not s.get("power"):
                    continue
                if d["kind"]=="airConditioner":
                    if s["acMode"]=="制冷" and air>s["target"]:
                        air=max(s["target"],air-dt/30)
                    elif s["acMode"]=="制热" and air<s["target"]:
                        air=min(s["target"],air+dt/30)
                    elif s["acMode"]=="除湿" and rh>40:
                        rh=max(40,rh-dt/20)
                if d["kind"]=="exhaustFan" and rh>50:
                    rh=max(50,rh-dt/30)
            if (air,rh)!=(room["air"],room["humidity"]):
                db.execute("UPDATE climate SET air=?,humidity=? WHERE room=?", (air,rh,room["room"]))
            gain=sum(d["s"]["brightness"]*3 for d in group if d["kind"] in LIGHTS and d["s"]["power"])
            shade=next((d["s"]["curtain"]/100 for d in group if d["kind"]=="curtain"),1)
            for d in group:
                d["air"],d["humidity"]=air,rh
                d["lux"]=min(200000,round(d["s"].get("lux",0)*shade+gain))
        for d in rows:
            state=d["s"]
            if not d["online"] or d["fault"]!="正常":
                continue
            if d["kind"]=="curtain" and dt and ("curtainGoal" in state or "sheerGoal" in state):
                for k in ("curtain","sheer"):
                    goal=state.get(k+"Goal")
                    if goal is not None:
                        state[k]+=max(-10,min(10,goal-state[k]))
                        if state[k]==goal:
                            del state[k+"Goal"]
                save_state(db,d["hardware"],state)
                if not ("curtainGoal" in state or "sheerGoal" in state):
                    db.execute("UPDATE events SET result='成功' WHERE device=? AND result='移动中'",(d["id"],))
            read={k:v for k,v in state.items() if k in CAPS and CAPS[k]["mode"] in ("read","write")}
            for k,v in state.items():
                if CAPS.get(k,{}).get("mode")!="measure":
                    continue
                if k in ("air","humidity"):
                    if k not in d:
                        continue
                    v=round(max(CAPS[k]["min"],min(CAPS[k]["max"],d[k]+v-CAPS[k]["default"])),1)
                elif k=="people":
                    v=c["people"]
                elif k=="lux":
                    v=d.get(k,v)
                read[k]=v
            if read:
                record(db,c["home"],d,stamp,wall,read)


def record(db,home,d,stamp,wall,read):
    did=d["id"]
    last=db.one("SELECT * FROM samples WHERE device=? ORDER BY id DESC LIMIT 1",did)
    raw=json.dumps(read)
    if last and last["room"]==d["room"] and last["readings"]==raw and 0<=stamp-last["stamp"]<60:
        if wall-last["wall"]>2:
            db.execute("UPDATE samples SET wall=? WHERE id=?",(wall,last["id"]))
        return
    db.execute("INSERT INTO samples(home,device,room,stamp,wall,readings) VALUES(?,?,?,?,?,?)",
               (home,did,d["room"],stamp,wall,raw))
    db.execute("""DELETE FROM samples WHERE device=? AND id <
        (SELECT id FROM samples WHERE device=? ORDER BY id DESC LIMIT 1 OFFSET 1439)""",(did,did))


def aggregate(values,metric):
    if not values:
        return None
    threshold=2 if metric=="air" else 10
    m=median(values)
    if len(values)==2 and abs(values[0]-values[1])>threshold:
        return None
    if len(values)>2 and sum(abs(x-m)<=threshold for x in values)<=len(values)/2:
        return None
    return round(m,1)


def summarize(devices):
    result={}
    for d in devices:
        if d["room"] in ("whole","unassigned"):
            continue
        for k in ("air","humidity"):
            if k not in d["keys"]:
                continue
            group=result.setdefault(d["room"],{}).setdefault(k,dict(values=[],sources=[]))
            if k in d["values"]:
                group["values"].append(d["values"][k])
                group["sources"].append(d["name"])
            group["value"]=aggregate(group["values"],k)
    return result
