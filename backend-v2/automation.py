import json
import guard_state
import scene_usage
from datetime import date,datetime,timedelta
from fastapi import APIRouter, Request, Query
from accounts import access
from base import Input, require
from catalog import describe,valid
from db import transaction,ident
from devices import populate as populate_devices
from engine import Context,comfort,record,plan
from environment import zone
from rules import Rule,evaluate,Value
from station import PENDING

router=APIRouter(prefix="/api/homes/{home}")


class Draft(Input):
    rule: Rule
    id: str = ""
    assume: dict[str,Value] = {}


def put(db,ctx,r,rid="",enabled=True):
    r.validate_for(ctx)
    state={}
    if r.kind=="manual":
        state["uses"]=scene_usage.infer(r,ctx.devices)
    else:
        # Establish the baseline with the current measurements, never synthesize an arrival.
        plan(ctx,rid,r,state)
    if rid:
        require(db.execute("UPDATE rules SET spec=?,runtime=? WHERE home=? AND id=?",
                   (r.model_dump_json(),json.dumps(state),ctx.home,rid)).rowcount,"找不到规则",404)
        db.execute("DELETE FROM keeper_allowed WHERE rule=?",(rid,))
    else:
        rid=ident()
        db.execute("INSERT INTO rules VALUES(?,?,?,?,?)",
                   (rid,ctx.home,r.model_dump_json(),enabled,json.dumps(state)))
    return rid


@router.post("/rules")
def save(request:Request,home:str,data:Draft):
    with transaction() as db:
        access(db,request,home,True)
        return {"id":put(db,Context(db,home),data.rule,data.id)}


@router.post("/rules/preview")
def preview(request:Request,home:str,data:Draft):
    with transaction(False) as db:
        access(db,request,home,True)
        ctx=Context(db,home)
        r=data.rule
        r.validate_for(ctx)
        event,ready,checks=evaluate(ctx,r,data.assume)
        actions=r.actions
        if r.kind=="comfort":
            temp=data.assume.get("air")
            require(temp is None or valid("air",temp),"温度假设有误")
            actions=comfort(ctx,r,{},ready,checks,temp)
        if r.kind=="guard":
            checks+=ctx.alerts()
        if r.kind=="time":
            checks.append("假设计划已到时")
        if r.kind=="guard" or r.hold:
            checks.append("假设已满足持续时间")
        for a in actions:
            d=ctx.devices[a.device]
            checks.append(d["name"]+" · "+(d["issue"] or describe(a.values)))
        if r.mode:
            checks.append("模式 → "+r.mode)
        return dict(ready=bool(event and ready and (actions or r.mode or r.kind=="guard")),checks=checks)


@router.post("/rules/{rid}/{operation}")
def operate(request:Request,home:str,rid:str,operation:str):
    with transaction() as db:
        user=access(db,request,home,operation!="run")
        row=db.one("SELECT * FROM rules WHERE id=? AND home=?",rid,home)
        require(row,"找不到规则",404)
        r=Rule.model_validate_json(row["spec"])
        if operation=="remove":
            db.execute("DELETE FROM rules WHERE id=?",(rid,))
        elif operation=="toggle":
            if not row["enabled"]:
                ctx=Context(db,home)
                r.validate_for(ctx)
                state={} if r.kind=="guard" else json.loads(row["runtime"])
                for k in ("gen","since","waiting","pending","cycle","guard"):
                    state.pop(k,None)
                plan(ctx,rid,r,state)
                db.execute("UPDATE rules SET runtime=? WHERE id=?",(json.dumps(state),rid))
            db.execute("UPDATE rules SET enabled=1-enabled WHERE id=?",(rid,))
        elif operation=="skip":
            require(r.kind=="time","仅计划可以跳过下一次")
            s=json.loads(row["runtime"])
            s["skip"]=not s.get("skip")
            db.execute("UPDATE rules SET runtime=? WHERE id=?",(json.dumps(s),rid))
        else:
            require(operation=="run" and r.kind=="manual" and row["enabled"],"该项目不能手动运行")
            run=run_manual(db,user,home,rid,r)
            return {"run":run}
        return {"ok":True}


def run_manual(db,user,home,rid,r):
    view=dict(houseId=home,uid=user["uid"],role=user["role"])
    populate_devices(db,view)
    ctx=Context(db,home,view)
    require(user["role"]!="member" or r.allowed(ctx.devices),"该场景包含超出你权限的操作",403)
    r.validate_for(ctx)
    _,ready,checks=evaluate(ctx,r)
    run=record(ctx,rid,r,"手动运行" if ready else "条件未满足，已跳过",checks,user["username"],
               r.actions if ready else [],r.mode if ready else None)
    return run


def reports(db,home,start=0,end=1e13,offset=0,limit=80):
    rows=db.rows("""SELECT * FROM runs WHERE home=? AND stamp>=? AND stamp<?
               ORDER BY stamp DESC,id DESC LIMIT ? OFFSET ?""",home,start,end,limit,offset)
    return hydrate_reports(db,rows)


def hydrate_reports(db,rows):
    for row in rows:
        row.update(json.loads(row.pop("detail")))
        row["events"]=db.rows("SELECT id,device,name,action,result,stamp FROM events WHERE run=? ORDER BY id",row["id"])
        results=[e["result"] for e in row["events"]]
        row["result"]=PENDING if PENDING in results else ("请留意" if row["issues"] or
            any(v!="成功" for v in results) or any(k in row["summary"] for k in
            ["跳过","超时","提醒","请检查","中断","暂停","守护异常 ·"]) else "完成")
    return rows


def populate(db,v):
    home=v["houseId"]
    admin=v["role"]!="member"
    devices={d["id"]:d for d in v["devices"]}
    v["rules"]=[]
    for row in db.rows("SELECT * FROM rules WHERE home=? ORDER BY rowid",home):
        r=Rule.model_validate_json(row["spec"])
        s=json.loads(row["runtime"])
        if not admin and r.kind!="manual":
            continue
        allowed=admin or r.allowed(devices)
        status=guard_state.phase(s) if r.kind=="guard" else "等待条件" if s.get("waiting") else "人工接管" if s.get("held") else "调节中" if s.get("cycle") else ""
        if admin and status=="守护中" and s.get("guard"):
            status+=" · "+"、".join(s["guard"])
        if admin and s.get("conflict"):
            status="冲突暂停，等待温区恢复"
        v["rules"].append(dict(id=row["id"],name=r.name,enabled=bool(row["enabled"]),
            guard=guard_state.status(s) if r.kind=="guard" and row["enabled"] else None,
            rule=r.model_dump() if allowed else None,skip=bool(s.get("skip")),status=status,due=s.get("due")))
        if admin and r.kind=="time":
            v["rules"][-1].update(water=s.get("water",0),lastDay=s.get("day",""))
        if allowed and r.kind=="manual":
            uses=s.get("uses") or scene_usage.infer(r,devices)
            v["rules"][-1]["uses"]=list(dict.fromkeys(uses+s.get("aiUses",[])))
    v["reports"]=reports(db,home) if admin else []
    if not admin:
        # Expose only the member's own manual runs and only while all targets are still authorized.
        allowed={x["id"] for x in v["rules"] if x["rule"]}
        v["reports"]=[x for x in reports(db,home) if x["actor"]==v["username"] and x["rule"] in allowed
                      and all(devices.get(k,{}).get("level")==2 for k in x["targets"])]
        for item in v["reports"]:
            item["checks"]=[]


@router.get("/journal")
def journal(request:Request,home:str,day:date,offset:int=Query(0,ge=0),device:str="",rule:str=""):
    with transaction(False) as db:
        user=access(db,request,home)
        admin=user["role"]!="member"
        tz=zone(db.one("SELECT zone FROM homes WHERE id=?",home)["zone"])
        start=datetime.combine(day,datetime.min.time(),tz)
        a,b=start.timestamp(),(start+timedelta(days=1)).timestamp()
        # Apply visibility before sharing one time-ordered page across both record types.
        page=db.rows("""SELECT e.id,e.stamp,0 AS report FROM events e
            JOIN devices d ON d.id=e.device LEFT JOIN grants g ON g.device=e.device AND g.uid=?
            LEFT JOIN runs r ON r.id=e.run WHERE e.home=? AND e.stamp>=? AND e.stamp<?
            AND (? OR (coalesce(g.level,CASE WHEN d.kind IN ('camera','people') THEN 0 ELSE 2 END)>0
            AND e.action NOT LIKE '授权 · %')) AND (?='' OR e.device=?) AND (?='' OR r.rule=?)
            UNION ALL
            SELECT id,stamp,1 FROM runs WHERE ? AND home=? AND stamp>=? AND stamp<?
            AND (?='' OR rule=?) AND (?='' OR EXISTS (SELECT 1 FROM events WHERE run=runs.id AND device=?))
            ORDER BY stamp DESC,report DESC,id DESC LIMIT 41 OFFSET ?""",
            user["uid"],home,a,b,admin,device,device,rule,rule,admin,home,a,b,rule,rule,device,device,offset)
        events=[r["id"] for r in page[:40] if not r["report"]]
        runs=[r["id"] for r in page[:40] if r["report"]]
        rows=db.rows("""SELECT id,name,actor,action,result,device,stamp,run FROM events
            WHERE id IN (SELECT value FROM json_each(?)) ORDER BY stamp DESC,id DESC""",json.dumps(events))
        records=db.rows("""SELECT * FROM runs WHERE id IN (SELECT value FROM json_each(?))
            ORDER BY stamp DESC,id DESC""",json.dumps(runs))
        return {"events":rows,"reports":hydrate_reports(db,records),"more":len(page)>40}
