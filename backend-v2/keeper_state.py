"""Member-specific briefing state. Manual watch never changes the household mode."""
import json
from datetime import datetime, timedelta
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import Field
from accounts import access
from base import Input, require
from db import transaction
from environment import clock, zone
from departure import uncertain
from devices import populate as populate_devices, latest_sample
from station import alive, linked, reason
import guard_state
from keeper_advice import recommendations
from rules import Rule

router = APIRouter(prefix="/api/homes/{home}/housekeeper")


def presence(db, home):
    return db.rows("""SELECT m.uid, coalesce(k.presence,'未知') state, coalesce(k.changed,0) revision
        FROM members m LEFT JOIN keeper_members k ON m.home=k.home AND m.uid=k.uid
        WHERE m.home=? ORDER BY m.rowid""", home)


def can_confirm(rows, uid):
    return (bool(rows) and all(r["state"] == "离家" for r in rows)
            and max(rows, key=lambda r: r["revision"])["uid"] == uid)


def upcoming(view):
    now = view["clock"]["stamp"]
    tz = zone(view["home"]["zone"])
    today = datetime.fromtimestamp(now, tz).date()
    plans = []
    for item in view["rules"]:
        rule = item["rule"]
        if not item["enabled"] or not rule or rule["kind"] != "time":
            continue
        due = item["due"]
        if not rule["countdown"]:
            start = max(today,datetime.fromtimestamp(item.get("water",0),tz).date())
            dates = ([datetime.fromisoformat(rule["date"]).date()] if rule["date"]
                     else [start + timedelta(days=n) for n in range(8)])
            due = None
            for day in dates:
                if not rule["date"] and day.weekday() not in rule["days"]:
                    continue
                at = datetime.fromisoformat(f'{day}T{rule["at"]}').replace(tzinfo=tz)
                if (at.timestamp() > max(now,item.get("water",0)) and day.isoformat()>item.get("lastDay","")
                        and datetime.fromtimestamp(at.timestamp(), tz) == at):
                    due = at.timestamp()
                    break
        if due and due > max(now,item.get("water",0)):
            plans.append(dict(id=item["id"], name=item["name"], stamp=due, skip=item["skip"]))
    return sorted(plans, key=lambda p: p["stamp"])


def household_guard(db, v, rows, watch):
    # Automatic rules are private. Share only a generic request to verify a manual watch.
    guards = [item["guard"] for item in v["rules"] if item.get("guard")]
    priority = ["守护异常", "等待恢复", "守护中", "离家确认中", "守护结束", "未开启"]
    auto = min(guards, key=lambda g: priority.index(g["phase"]), default=None)
    people = next((d["values"].get("people") for d in v["devices"] if d["kind"]=="people"), None)
    if watch and v["role"]=="member" and people is None:
        sensor = db.one("SELECT id FROM devices WHERE home=? AND kind='people' AND removed=0",v["houseId"])
        if sensor:
            dev = linked(db,sensor["id"])
            _, sample = latest_sample(db,dev,reason(dev,alive(db)))
            people = sample.get("people")
    if (watch or auto) and guard_state.conflict(people, bool(watch), any(r["state"]=="在家" for r in rows)):
        if auto and auto.get("disputed"):
            return auto
        return dict(phase="守护异常", level="重要", since=None, disputed=True,
                    detail="在家状态需要核实，请成员重新确认。相关自动操作已暂停。")
    if auto and auto["phase"] in ("守护异常","等待恢复"):
        return auto
    if watch:
        if auto and auto["phase"]=="离家确认中":
            return dict(auto, detail="手动巡检已开启。自动守护仍需连续 3 分钟无人。")
        return auto if auto and auto["phase"]=="守护中" else dict(
            phase="守护中", level="提示", since=watch["started"], detail="成员已确认离家，正在手动巡检。")
    return auto or dict(phase="未开启", level="提示", since=None, detail="全员标记离家后，最后一人可确认开启手动巡检。")


def empty_long(db,v,rows):
    """Require uninterrupted, visible whole-home samples even without a guard rule."""
    sensor = next((d for d in v["devices"] if d["kind"]=="people"),None)
    if not sensor or uncertain(sensor) or sensor["values"].get("people")!=0 or any(
            row["state"]=="在家" for row in rows):
        return False
    now = last = v["clock"]["stamp"]
    for row in db.rows("SELECT stamp,readings FROM samples WHERE device=? ORDER BY id DESC LIMIT 16",sensor["id"]):
        if not -1<=last-row["stamp"]<=90 or json.loads(row["readings"]).get("people")!=0:
            return False
        last = row["stamp"]
        if now-last>=600:
            return True
    return False


def populate(db, v):
    home, uid = v["houseId"], v["uid"]
    rows = presence(db, home)
    watch = db.one("SELECT started FROM keeper_watch WHERE home=?", home)
    guard = household_guard(db,v,rows,watch)
    inspecting = watch or guard["phase"]=="守护中" or guard.get("inspecting")
    allowed = [] if v["role"] == "member" else [r["rule"] for r in db.rows(
        "SELECT rule FROM keeper_allowed JOIN rules ON rules.id=rule WHERE home=?", home)]
    kept = {row["device"]:row["event"] for row in db.rows(
        "SELECT device,event FROM keeper_keep WHERE home=?", home)}
    retained = []
    member = db.one("SELECT seen,learning FROM keeper_members WHERE home=? AND uid=?", home, uid)
    allowed_devices = {d["id"] for d in v["devices"] if d["level"]==2}
    presets = {x["device"]: json.loads(x["settings"]) for x in db.rows(
        "SELECT device,settings FROM keeper_presets WHERE home=? AND uid=?", home, uid)
        if x["device"] in allowed_devices}
    alerts = []
    for d in v["devices"]:
        problem = uncertain(d)
        last = (d["last"] or {}).get("result")
        if not problem and inspecting:
            values = d["values"]
            if values.get("locked") is False:
                problem = "门未锁"
            elif values.get("open") or values.get("contact"):
                problem = "门窗打开"
            elif d["kind"] == "contact" and "contact" not in values:
                problem = "门窗读数待核实"
            elif values.get("stage") == "工作":
                problem = "烹饪中，请核实"
            elif values.get("power") or values.get("cleaning"):
                problem = "离家期间仍在运行"
        if not problem and last in ("设备拒绝执行", "网关离线", "设备离线", "设备已断开"):
            problem = "上次操作未完成 · " + last
        if problem in ("烹饪中，请核实","离家期间仍在运行") and kept.get(d["id"]) == (d["last"] or {}).get("id",0):
            retained.append(d["id"])
        elif problem and problem!="网关离线":
            if d["kind"]=="people" and guard["phase"] in ("等待恢复","守护异常"):
                continue
            level = "紧急" if problem in ("门未锁","门窗打开","烹饪中，请核实") else "一般"
            alerts.append(dict(id=d["id"], status=problem, level=level))
    alerts.sort(key=lambda a:a["level"]!="紧急")
    reminders = [item["name"]+" · "+item["status"] for item in v["rules"]
                 if item["enabled"] and item["rule"] and item["status"].startswith("冲突暂停")]
    if v["gateway"] and not v["gateway"]["online"] and guard["phase"] not in ("等待恢复","守护异常"):
        reminders.append("网关离线，请检查网关连接。")
    v["keeper"] = dict(guard=guard, alerts=alerts, reminders=reminders, presence=rows, confirm=can_confirm(rows, uid) and not watch,
                       allowed=allowed, retained=retained,
                       watch=watch, seen=member["seen"] if member else 0, plans=upcoming(v),
                       learning=bool(member["learning"]) if member else True, presets=presets,
                       emptyLong=empty_long(db,v,rows),
                       preferences={did:p["brightness"] for did,p in presets.items() if "brightness" in p})
    day = datetime.fromtimestamp(v["clock"]["stamp"],zone(v["home"]["zone"])).date().isoformat()
    muted = {r["suggestion"]:r["until_day"] for r in db.rows(
        "SELECT suggestion,until_day FROM keeper_choices WHERE home=? AND uid=? AND until_day>?",home,uid,day)}
    tips = recommendations(v)
    v["keeper"]["advice"] = [item for item in tips if item["key"] not in muted]
    v["keeper"]["deferred"] = [dict(key=t["key"],title=t["title"]) for t in tips
                               if t["key"] in muted and muted[t["key"]]!="9999-12-31"]


class Presence(Input):
    state: Literal["在家", "离家", "未知", "确认无人"]
    revision: int = Field(ge=0)


@router.post("/presence")
def mark(request: Request, home: str, data: Presence):
    with transaction() as db:
        user = access(db, request, home)
        rows = presence(db, home)
        version = max(r["revision"] for r in rows)
        require(version == data.revision, "成员状态已变，请重新确认", 409)
        if data.state == "确认无人":
            require(can_confirm(rows, user["uid"]), "需要全员标记离家，由最后一人确认", 409)
            db.execute("INSERT OR IGNORE INTO keeper_watch VALUES(?,?,?)",
                       (home, clock(db,home)["stamp"], user["uid"]))
        else:
            db.execute("""INSERT INTO keeper_members(home,uid,presence,changed) VALUES(?,?,?,?)
                ON CONFLICT(home,uid) DO UPDATE SET presence=excluded.presence,changed=excluded.changed""",
                       (home, user["uid"], data.state, version+1))
            if data.state != "离家":
                db.execute("DELETE FROM keeper_watch WHERE home=?", (home,))
    return {"ok": True}


class Read(Input):
    through: int = Field(gt=0)


class ExceptionRule(Input):
    rule: str
    allow: bool


@router.post("/exception")
def exception(request: Request, home: str, data: ExceptionRule):
    with transaction() as db:
        access(db,request,home,True)
        row = db.one("SELECT spec FROM rules WHERE home=? AND id=?",home,data.rule)
        require(row and Rule.model_validate_json(row["spec"]).kind in ("time","event","when"),
                "该规则不适用",409)
        if data.allow:
            db.execute("INSERT OR IGNORE INTO keeper_allowed VALUES(?)",(data.rule,))
        else:
            db.execute("DELETE FROM keeper_allowed WHERE rule=?",(data.rule,))
    return {"ok":True}


class Keep(Input):
    device: str
    event: int
    keep: bool
    started: float


@router.post("/keep")
def keep(request: Request, home: str, data: Keep):
    with transaction() as db:
        user = access(db,request,home)
        require(db.one("SELECT 1 FROM keeper_watch WHERE home=? AND started=?",home,data.started),
                "巡检已变化",409)
        view = dict(houseId=home,role=user["role"],uid=user["uid"])
        populate_devices(db,view)
        d = next((d for d in view["devices"] if d["id"]==data.device and d["level"]==2), None)
        require(d,"无权操作此设备",403)
        require((d["last"] or {}).get("id",0)==data.event and not uncertain(d),"设备状态已变化",409)
        if data.keep:
            values = d["values"]
            require(values.get("power") or values.get("cleaning") or values.get("stage")=="工作",
                    "设备已停止",409)
            db.execute("INSERT OR REPLACE INTO keeper_keep VALUES(?,?,?)",(home,data.device,data.event))
        else:
            db.execute("DELETE FROM keeper_keep WHERE home=? AND device=?",(home,data.device))
    return {"ok":True}


@router.post("/read")
def mark_read(request: Request, home: str, data: Read):
    from homes import snapshot
    with transaction() as db:
        user = access(db, request, home)
        view = snapshot(db, request)
        require(any(e["id"] == data.through for e in view["logs"]), "动态已变化，请刷新", 409)
        db.execute("""INSERT INTO keeper_members(home,uid,seen) VALUES(?,?,?)
            ON CONFLICT(home,uid) DO UPDATE SET seen=max(seen,excluded.seen)""",
                   (home, user["uid"], data.through))
    return {"ok": True}
