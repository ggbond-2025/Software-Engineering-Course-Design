"""Personal suggestions from current authorized readings. No control happens here."""
from hashlib import sha256
from datetime import datetime

from catalog import LIGHTS
from departure import uncertain
from environment import zone
from rules import Rule
from scene_usage import occasions, available
from keeper_needs import comfort, climate_target

FIELDS = ("brightness","kelvin","target","acMode","fan","volume","curtain","sheer","suction","deskHeight")


def bedtime_checks(v):
    notices = []
    checked = 0
    rooms = {r["id"]:r["name"] for r in v["rooms"]}
    for d in v["devices"]:
        k = d["kind"]
        if k not in ("smartLock","smartDoor","contact","riceCooker"):
            continue
        checked += 1
        vals = d["values"]
        if uncertain(d) or (k=="contact" and "contact" not in vals):
            status = "状态待核实"
        elif vals.get("open") or vals.get("contact"):
            status = "仍开着"
        elif vals.get("locked") is False:
            status = "未锁"
        elif vals.get("stage")=="工作":
            status = "正在烹饪"
        else:
            continue
        room = rooms.get(d["room"],"")
        notices.append(("" if d["name"].startswith(room) else room)+d["name"]+status)
    if notices:
        return "睡前请核实"+"、".join(notices)+"。"
    if not checked:
        return "没有可查看的门窗、门锁或烹饪设备，请睡前现场核实。"
    return f"已检查 {checked} 台可见的门窗、门锁或烹饪设备，未发现需要提醒的情况。"


def linked_rule(v,kind,match):
    candidates = [r for r in v["rules"] if r["rule"] and r["rule"]["kind"]==kind and match(r["rule"])]
    return max(candidates,key=lambda r:(r["enabled"],r["status"]=="调节中"),default=None)


def timed_draft(sensor,name,at,actions,conditions,mode=None):
    checks = [dict(source=sensor["id"],key="people",op="gt",value=0),
              dict(source="home",key="mode",op="eq",value="日常"),*conditions]
    return Rule(name=("定时"+name)[:48],kind="time",at=at,conditions=checks,
                actions=actions,mode=mode).model_dump()


def time_advice(v,now,devices,sensor,add):
    """Offer a preview, never replay a schedule crossed by a simulator clock jump."""
    rooms = {r["id"]:r["name"] for r in v["rooms"]}
    available = {d["id"]:d for d in devices if d["level"]==2 and d["room"] in rooms
                 and d["id"] not in v["keeper"]["retained"]}
    today = now.date().isoformat()
    hm = now.strftime("%H:%M")
    linked = set()

    def offer(kind,d,title,why,values,at,conditions=(),mode=None,scene=None,question=None):
        actions = scene["rule"]["actions"] if scene else [dict(device=d["id"],values=values)]
        def matches(r):
            return (not r["countdown"] and (r["date"]==today if r["date"] else now.weekday() in r["days"])
                    and r["mode"]==mode and r["actions"]==actions)
        item = linked_rule(v,"time",matches)
        extra = {}
        if scene and scene["enabled"]:
            extra["sceneId"] = scene["id"]
        if item:
            linked.add(item["id"])
            extra["ruleId"] = item["id"]
            at = item["rule"]["at"]
            due = now.replace(hour=int(at[:2]),minute=int(at[3:]),second=0,microsecond=0).timestamp()
            report = next((x for x in v["reports"] if x["rule"]==item["id"]
                           and due<=x["stamp"]<=now.timestamp()),None)
            if not item["enabled"]:
                status = "已暂停"
            elif item["status"]=="等待条件":
                status = "正在等待条件"
            elif report:
                status = report["summary"]+" · "+report["result"]
            elif at>hm and (item.get("water",0)>=due or item.get("lastDay","")>=today):
                status = "时钟已回拨，本次不会重复触发"
            elif at<=hm:
                status = "未见本次执行记录，跳过的时间不会补跑"
            elif item["skip"]:
                status = "已设置跳过下次"
            elif item["status"]:
                status = item["status"]
            else:
                status = "到时将检查条件"
                if kind=="evening":
                    values = None
            why += f'「{item["name"]}」{at}，{status}。'
        elif scene:
            extra["ruleId"] = scene["id"]
        if (not item and sensor and v["role"]!="member" and
                (not scene or scene["enabled"] and not scene["rule"]["conditions"]
                              and not any(a.get("adaptive") for a in actions))):
            extra["draft"] = timed_draft(sensor,scene["name"] if scene else title,at,actions,conditions,mode)
        add(kind,d,title,why,values,question,**extra)

    if now.hour>=22:
        anchor = next((d for d in v["devices"] if d["level"]==2 and d["room"] in rooms),None)
        if anchor:
            scenes = [i for i in v["rules"] if (r:=i["rule"]) and r["kind"]=="manual"
                      and r["mode"] in (None,"夜晚") and r["actions"] and "睡眠" in occasions(i)
                      and all(a["device"] in available for a in r["actions"])]
            scene = max(scenes,key=lambda i:i["enabled"],default=None)
            why = f"现在是 {hm}。"+bedtime_checks(v)
            if scene:
                why += f'也可预览「{scene["name"]}」场景。' if scene["enabled"] else f'「{scene["name"]}」场景已暂停。'
                offer("bedtime",anchor,"准备休息了吗？",why,None,"22:00",mode=scene["rule"]["mode"],scene=scene,question="我准备睡觉了")
            else:
                add("bedtime",anchor,"准备休息了吗？",why,question="我准备睡觉了")

    for d in available.values():
        room,vals = d["room"],d["values"]
        name = rooms[room]
        if d["kind"]=="curtain":
            opening = vals.get("curtain")
            if opening is None:
                continue
            air = v["environment"].get(room,{}).get("air",{}).get("value")
            if 6<=now.hour<10 and opening<90 and (air is None or air<29):
                offer("morning",d,"让"+name+"透点晨光",f"早上 {hm}，窗帘开度 {opening}%，要拉开采光吗？",
                      dict(curtain=100),"07:30",[dict(source=room,key="air",op="lt",value=29)] if air is not None else [])
            elif 6<=now.hour<17 and opening>30 and air is not None and air>=29:
                offer("shade",d,name+("午间遮阳" if now.hour>=10 else "晨间遮阳"),f"现在是 {hm}，{name}室温 {air:g}℃。建议把窗帘从 {opening}% 合到 30%，减少日晒。",
                      dict(curtain=30),"12:00",[dict(source=room,key="air",op="ge",value=29),
                                               dict(source=d["id"],key="curtain",op="gt",value=30)])
            elif now.hour>=17 and opening>0:
                offer("evening",d,name+"晚间合帘",f"现在是 {hm}，窗帘仍有 {opening}% 开度，合帘可保护隐私。",
                      dict(curtain=0),"20:00")
        elif now.hour<6 and d["kind"]=="night" and vals.get("power") and vals.get("brightness",0)>15:
            offer("soft",d,name+"夜间柔光",f"现在是 {hm}，可把小夜灯调到 12%，保留起夜照明。",
                  dict(brightness=12),"00:30",[dict(source=d["id"],key="power",op="eq",value=True),
                                             dict(source=d["id"],key="brightness",op="gt",value=15)])
        elif now.hour<6 and d["kind"] in ("tv","speaker") and vals.get("power"):
            offer("quiet",d,"建议关闭"+d["name"],f"现在是 {hm}，{name}的{d['name']}还开着，可以关闭以免打扰休息。",
                  dict(power=False),"00:30")

    for plan in v["keeper"]["plans"]:
        if plan["id"] in linked or plan["stamp"]-now.timestamp()>3600:
            continue
        item = next(r for r in v["rules"] if r["id"]==plan["id"])
        anchor = next((available[a["device"]] for a in item["rule"]["actions"] if a["device"] in available),None)
        if anchor:
            at = datetime.fromtimestamp(plan["stamp"],now.tzinfo).strftime("%H:%M")
            status = "已设置跳过下次" if plan["skip"] else "到时将检查条件"
            add("plan:"+item["id"],anchor,"即将到时 · "+item["name"],f"家庭时间 {at}，{status}。",ruleId=item["id"])


def temperature_advice(v,d,name,air,sensor,now,add):
    item = comfort(v,d)
    vals = d["values"]
    why = f"{name}室温 {air:g}℃。"
    link = {}
    hot,cold = air>=29,air<18
    if item:
        link["ruleId"] = item["id"]
        r = item["rule"]
        status = (item["status"] or "已启用") if item["enabled"] else "已暂停"
        why += f'「{item["name"]}」{status}，舒适区 {r["low"]}–{r["high"]}℃。'
        if item["enabled"] and r["sensor"] in (d["room"],d["id"]):
            hot,cold = air>r["high"],air<r["low"]
    active = item and item["enabled"] and item["status"]=="调节中"
    humidity=v["environment"].get(d["room"],{}).get("humidity",{}).get("value")
    humid=humidity is not None and humidity>=70
    if not active and not (hot or cold):
        if humid and not vals.get("power") and not (item and item["enabled"] and item["status"].startswith("冲突暂停")):
            add("humid",d,name+"湿度偏高",why+f"相对湿度 {humidity:g}%，可以用空调除湿。",
                dict(power=True,acMode="除湿"),**link)
        return
    mode = "制冷" if hot else "制热"
    temp,source = climate_target(v,d,hot,air)
    if vals.get("power"):
        why += f'当前{vals["acMode"]}，目标 {vals["target"]}℃。'
        add("climate",d,d["name"]+"运行中",why,**link)
        return
    if temp is None:
        add("climate",d,name+"适合通风",source,**link)
        return
    values = dict(power=True,target=temp,acMode=mode)
    if sensor and v["role"]!="member" and v["home"]["mode"]=="日常" and not (item and item["enabled"]):
        scheduled = linked_rule(v,"time",lambda r:any(a["device"]==d["id"] and a["values"].get("power")
                                and a["values"].get("acMode",mode)==mode for a in r["actions"]))
        if scheduled:
            link["ruleId"] = scheduled["id"]
            state = "已启用" if scheduled["enabled"] else "已暂停"
            why += f'已有计划「{scheduled["name"]}」{state}。'
        else:
            checks = [dict(source=d["room"],key="air",op="ge" if hot else "lt",value=29 if hot else 18),
                      dict(source=d["id"],key="power",op="eq",value=False)]
            checks.extend(dict(source=s["id"],key="contact",op="eq",value=False) for s in v["devices"]
                          if s["room"]==d["room"] and s["kind"]=="contact")
            if len(checks)<=18:
                link["draft"] = timed_draft(sensor,name+mode,now.strftime("%H:%M"),
                                             [dict(device=d["id"],values=values)],checks)
    if active or item and item["enabled"] and item["status"].startswith("冲突暂停"):
        add("climate",d,d["name"]+"温控待核实",why+"空调当前关闭，请检查自动化记录。",**link)
        return
    if humid:
        why+=f"湿度 {humidity:g}%，空调不能同时开启两种模式，建议先{mode}。"
    add("warm" if hot else "cold",d,"建议开启"+d["name"],
        why+(source+"。要不要我帮你开启空调？" if "室内" in source else
             f"要不要我按{source}帮你{mode}至 {temp}℃？"),values,**link)


def recommendations(v):
    desk = v["keeper"]
    guard = desk["guard"]
    away = bool(desk["watch"] or guard["phase"]=="守护中")
    disputed = guard["phase"] in ("守护异常","等待恢复","离家确认中")
    rooms = {r["id"]:r["name"] for r in v["rooms"]}
    devices = [d for d in v["devices"] if not uncertain(d)]
    sensor = next((d for d in v["devices"] if d["kind"]=="people"),None)
    people = sensor["values"].get("people") if sensor and not uncertain(sensor) else None
    marked = [p["state"] for p in desk["presence"]]
    vacant = (v["home"]["mode"] in ("离家","度假") or people==0 or
              sensor is not None and people is None or marked and all(s=="离家" for s in marked))
    present = people>0 if people is not None else sensor is None and "在家" in marked
    tips = []
    scenes=available(v)
    goals={"warm":"降温","cold":"升温","humid":"除湿","dark":"调亮","shade":"遮阳","soft":"柔光"}

    def add(kind,device,title,why,values=None,question=None,**extra):
        key = sha256((kind+":"+device["id"]).encode()).hexdigest()
        if kind in goals and values:
            goal=goals[kind]
            extra["goal"]=goal
            local={d["id"] for d in devices if d["room"]==device["room"]}
            match=next((s for s in scenes if not s["rule"]["mode"] and goal in occasions(s)
                        and all(a["device"] in local for a in s["rule"]["actions"])),None)
            if match:
                why+=f'可优先查看已有场景「{match["name"]}」。'
                extra["hasScene"]=True
        tips.append(dict(key=key,device=device["id"],title=title,why=why,values=values,question=question,**extra))

    now = datetime.fromtimestamp(v["clock"]["stamp"],zone(v["home"]["zone"]))
    if present and not (vacant or away or disputed) and v["home"]["mode"]=="日常":
        time_advice(v,now,devices,sensor,add)

    for d in devices:
        did,room,values = d["id"],d["room"],d["values"]
        name = rooms.get(room,"全屋")
        pref = desk["presets"].get(did,{})
        if d["level"]!=2 or did in desk["retained"]:
            continue
        if (away or desk.get("emptyLong")) and not disputed and values.get("power") and d["kind"] in (
                *LIGHTS,"tv","speaker","airConditioner"):
            reason = "离家巡检中" if away else "全屋已连续至少 10 分钟无人"
            add("away",d,"建议关闭"+d["name"],reason+"，这台设备仍在运行。",{"power":False})
            continue
        if away or disputed or vacant or room not in rooms:
            continue
        nearby = [s for s in devices if s["room"]==room]
        if d["kind"]=="airConditioner":
            opened = next((s for s in nearby if s["values"].get("contact") is True),None)
            air = v["environment"].get(room,{}).get("air",{}).get("value")
            if opened and values.get("power"):
                add("window",d,"请检查"+name+"的门窗",f'{opened["name"]}显示开启，{d["name"]}正在运行。请手动关闭门窗。')
            elif present and not opened and air is not None:
                temperature_advice(v,d,name,air,sensor,now,add)
        if now.hour<6 and d["kind"]=="night":
            continue
        if "brightness" in values and values["power"] and values["brightness"]<100:
            lux = [s["values"]["lux"] for s in nearby if "lux" in s["values"]]
            if lux and max(lux)<100:
                target = min(100,max(values["brightness"]+10,pref.get("brightness",0)))
                add("dark",d,"建议调亮"+d["name"],f"{name}照度低于 100 lux，最高读数 {max(lux):g} lux。",
                    dict(brightness=target))
    return tips
