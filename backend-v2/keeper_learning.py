"""Suggestions are based on a member's own confirmed manual controls."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import os
from statistics import median
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field
from accounts import access
from base import Input, require
from catalog import describe, valid
from db import transaction
from environment import zone
from homes import snapshot
from rules import Rule
from keeper_advice import FIELDS
from backend.services.assistant_chat import answer_from_facts

router = APIRouter(prefix="/api/homes/{home}/housekeeper")
LEARNABLE = {"power", *FIELDS}


def patterns(events, tz):
    """Count repeated combinations and single-device routines by local calendar day."""
    repeats = defaultdict(dict)
    start,actions = None,{}

    def record():
        if not 1<=len(actions)<=64:
            return
        dt = datetime.fromtimestamp(start,tz)
        minute = dt.hour*60+dt.minute
        slot = minute//30 if len(actions)==1 else None
        signature = json.dumps(actions,sort_keys=True)
        repeats[signature,slot].setdefault(dt.date().isoformat(),minute)

    for event in events:
        values = json.loads(event["payload"])
        if not values or not LEARNABLE.issuperset(values):
            continue
        if start is None or event["stamp"]-start>300:
            record()
            start,actions = event["stamp"],{}
        actions.setdefault(event["device"],{}).update(values)
    record()
    for (signature,slot),days in sorted(repeats.items(),key=lambda item:-len(item[1])):
        if len(days)<3:
            continue
        times = list(days.values())
        minute = int(median(times))
        at = f"{minute//60:02}:{minute%60:02}"
        yield signature,slot,sorted(days),at,max(times)-min(times)<=30


def learned(db,v):
    home,uid = v["houseId"],v["uid"]
    now = v["clock"]["stamp"]
    tz = zone(v["home"]["zone"])
    today = datetime.fromtimestamp(now,tz).date().isoformat()
    targets = {d["id"]:d for d in v["devices"] if d["level"]==2}
    hidden = [dict(key=row["suggestion"],label=row["label"],untilDay=row["until_day"])
              for row in db.rows("""SELECT * FROM keeper_choices WHERE home=? AND uid=?
                                    AND until_day>? ORDER BY rowid DESC""",home,uid,today)
              if all(did in targets for did in json.loads(row["targets"]))]
    result = dict(hidden=hidden,scenes=[],suggestions={},preferenceKeys={},brightness={},fields=FIELDS)
    if not v["keeper"]["learning"]:
        return result
    events = db.rows("""SELECT id,stamp,device,payload FROM events WHERE home=? AND actor=?
        AND run IS NULL AND payload IS NOT NULL AND result='成功' AND stamp BETWEEN ? AND ?
        AND id>coalesce((SELECT learned_after FROM keeper_members WHERE home=? AND uid=?),0)
        AND NOT EXISTS(SELECT 1 FROM keeper_omitted WHERE event=events.id)
        ORDER BY stamp,id""",home,v["username"],now-90*86400,now+1,home,uid)
    events = [e for e in events if e["device"] in targets]
    recent = defaultdict(list)
    for event in events:
        did = event["device"]
        for field,value in json.loads(event["payload"]).items():
            if field in FIELDS and field in targets[did]["keys"] and valid(field,value):
                recent[did,field].append(dict(value=value,stamp=event["stamp"]))
    for (did,field),rows in recent.items():
        if len(rows)<3:
            continue
        values = [r["value"] for r in rows[-3:]]
        if isinstance(values[0],str):
            value,count = Counter(values).most_common(1)[0]
            if count<2:
                continue
        else:
            value = median(values)
        suggestion = dict(value=value,evidence=rows[-3:])
        result["suggestions"].setdefault(did,{})[field] = suggestion
        if field=="brightness":
            result["brightness"][did] = suggestion

    muted = {row["key"] for row in hidden}
    # Keep the evidence available for editing. Only unsaved, visible devices need a card.
    for did in result["suggestions"]:
        key = hashlib.sha256(("preference:"+did).encode()).hexdigest()
        if key not in muted and did not in v["keeper"]["presets"]:
            result["preferenceKeys"][did] = key
    existing = [{a["device"]:a["values"] for a in r["rule"]["actions"]} for r in v["rules"]
                if r["rule"] and r["rule"]["kind"] in ("manual","time")]
    for signature,slot,dates,at,regular in patterns(events,tz):
        suffix = "" if slot is None else f"@{slot}"
        key = hashlib.sha256((v["username"]+signature+suffix).encode()).hexdigest()
        actions = json.loads(signature)
        if key in muted or actions in existing:
            continue
        name = "日常组合"
        if len(actions)==1:
            name = targets[next(iter(actions))]["name"]+"日常安排"
        elif any(targets[k]["kind"]=="tv" and a.get("power") for k,a in actions.items()):
            name = "家庭观影"
        draft = Rule(kind="manual",name=name[:48],at=at,
                     actions=[dict(device=k,values=a) for k,a in actions.items()]).model_dump()
        result["scenes"].append(dict(key=key,dates=dates,regular=regular,draft=draft,actor=v["username"]))
        if len(result["scenes"])>=5:
            break
    return result


@router.get("/learning")
def learning(request:Request,home:str):
    with transaction(False) as db:
        access(db,request,home)
        return learned(db,snapshot(db,request))


def insights(request,home,handled=()):
    with transaction(False) as db:
        uid = access(db,request,home)["uid"]
        v = snapshot(db,request)
        data = learned(db,v)
    devices = {d["id"]:d["name"] for d in v["devices"]}
    facts = [(a["title"]+"。",a["why"]) for a in v["keeper"]["advice"] if a["key"] not in handled]
    for scene in data["scenes"]:
        if scene["key"] in handled:
            continue
        actions = "、".join(devices[a["device"]]+describe(a["values"]) for a in scene["draft"]["actions"])
        when = scene["draft"]["at"]+"左右" if scene["regular"] else ""
        title = "可以将这组操作保存为场景。" if v["role"]!="member" else "你最近有一项重复的生活习惯。"
        facts.append((title,f'近 90 天有 {len(scene["dates"])} 天在{when}重复这些操作。'+actions))
    for did in data["preferenceKeys"]:
        fields = data["suggestions"][did]
        values = {k:s["value"] for k,s in fields.items()}
        title = "建议为"+devices[did]+"保存个人偏好。"
        facts.append((title,"按每项最近三次成功操作统计，"+describe(values)+"。"))
    return uid,[dict(id=str(i),type="activity",text=text,reason=reason)
                for i,(text,reason) in enumerate(facts[:5])]


@router.get("/insight")
def insight(request:Request,home:str,handled:str=""):
    done = set(handled.split(","))
    uid,facts = insights(request,home,done)
    require(facts,"目前没有足够的记录或环境建议。",409)
    if os.getenv("QI_LOCAL_AI")=="1":
        # Only accept the model's selection. Saved/applied status and the
        # explanation always come from the revalidated household evidence.
        _,refs,source = answer_from_facts("优先考虑安全和当前环境，再看生活习惯。只选一项最有用的建议，引用其唯一编号，回答限十字。",{},facts)
        require((uid,facts)==insights(request,home,done),"建议已更新，请重新分析。",409)
        if source=="local-model" and refs:
            return dict(text=refs[0]["text"],basis=[refs[0]["reason"]],source=source)
    return dict(text=facts[0]["text"]+facts[0]["reason"],basis=[],source="fallback")


class Choice(Input):
    key: str = Field(pattern="^[0-9a-f]{64}$")
    action: Literal["明天再看","忽略","恢复"]


@router.post("/choices")
def choice(request:Request,home:str,data:Choice):
    with transaction() as db:
        user = access(db,request,home)
        uid = user["uid"]
        if data.action=="恢复":
            db.execute("DELETE FROM keeper_choices WHERE home=? AND uid=? AND suggestion=?",(home,uid,data.key))
            return {"ok":True}
        v = snapshot(db,request)
        findings = learned(db,v)
        labels = {s["key"]:(s["draft"]["name"],[a["device"] for a in s["draft"]["actions"]]) for s in findings["scenes"]}
        keys = findings["preferenceKeys"]
        labels.update({keys[d["id"]]:(d["name"]+"的偏好建议",[d["id"]])
                       for d in v["devices"] if d["id"] in keys})
        labels.update({a["key"]:(a["title"],[a["device"]]) for a in v["keeper"]["advice"]})
        require(data.key in labels,"建议已变化",403 if user["role"]=="member" else 409)
        day = datetime.fromtimestamp(v["clock"]["stamp"],zone(v["home"]["zone"])).date()
        until = (day+timedelta(days=1)).isoformat() if data.action=="明天再看" else "9999-12-31"
        label,devices = labels[data.key]
        db.execute("INSERT OR REPLACE INTO keeper_choices VALUES(?,?,?,?,?,?)",
                   (home,uid,data.key,until,label,json.dumps(devices)))
    return {"ok":True}


class Memory(Input):
    action: Literal["开启","暂停","清除记录"]


@router.post("/memory")
def memory(request:Request,home:str,data:Memory):
    with transaction() as db:
        uid = access(db,request,home)["uid"]
        db.execute("INSERT OR IGNORE INTO keeper_members(home,uid) VALUES(?,?)",(home,uid))
        if data.action=="清除记录":
            db.execute("DELETE FROM keeper_selections WHERE home=? AND uid=?", (home,uid))
            db.execute("""UPDATE keeper_members SET learned_after=coalesce(
                (SELECT max(id) FROM events WHERE home=?),0) WHERE home=? AND uid=?""",(home,home,uid))
        else:
            db.execute("UPDATE keeper_members SET learning=? WHERE home=? AND uid=?",(data.action=="开启",home,uid))
    return {"ok":True}


class Preference(Input):
    device: str
    event: int | None = None
    values: dict | None = None


@router.post("/preference")
def preference(request:Request,home:str,data:Preference):
    with transaction() as db:
        user = access(db,request,home)
        v = snapshot(db,request)
        d = next((d for d in v["devices"] if d["id"]==data.device and d["level"]==2),None)
        require(d and set(d["keys"]).intersection(FIELDS),"没有该设备的偏好设置权限",403)
        values = data.values
        if data.event is not None:
            require(values is None,"请选择一种保存方式")
            row = db.one("""SELECT payload FROM events WHERE id=? AND device=? AND home=? AND actor=?
                         AND result='成功' AND run IS NULL AND payload IS NOT NULL""",
                         data.event,data.device,home,user["username"])
            value = json.loads(row["payload"]).get("brightness") if row else None
            require(type(value) is int,"只能保存本人已确认的亮度",409)
            values = {**v["keeper"]["presets"].get(data.device,{}),"brightness":value}
        args = (home,user["uid"],data.device)
        if values is None:
            db.execute("DELETE FROM keeper_presets WHERE home=? AND uid=? AND device=?",args)
        else:
            require(values and all(k in FIELDS and k in d["keys"] and valid(k,x) for k,x in values.items()),
                    "请检查设备支持的偏好和取值范围",422)
            db.execute("INSERT OR REPLACE INTO keeper_presets VALUES(?,?,?,?)",(*args,json.dumps(values)))
    return {"ok":True}
