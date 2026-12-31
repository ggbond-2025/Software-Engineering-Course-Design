"""Turn local model goals into bounded, reproducible household proposals."""
import json
import math
import re

from base import require
from catalog import LIGHTS, check
from db import transaction
from departure import uncertain
import keeper_commands as commands
import keeper_scenes
import keeper_needs as needs
from keeper_advice import bedtime_checks
from scene_usage import topics

# The model can combine goals or recognise an unfamiliar description. Only the
# household snapshot supplies rooms, actual devices, supported keys and values.
PATTERNS = {
    "睡眠": r"准备睡|要睡|想睡|该睡|睡觉了|准备休息|想休息了|准备入睡|该休息了|"
          r"^(?:我|我现在)?(?:有点儿?|有些|好|很|太|真)?困(?:死)?了?[啊呀啦呢~]*$|^晚安$",
    "降温": r"太热|很热|有点热|好热|好烫|热死|这么热|又热|闷热|热得|热的|降温|热爆|像蒸笼|都(?:很|太|有点)?热|凉快些|凉快一点",
    "升温": r"太冷|很冷|有点冷|好冷|冷死|这么冷|冷得|冻死|好冻|暖和起来|都(?:很|太|有点)?冷|升温",
    "除湿": r"潮湿|好潮|太潮|湿气重|湿度太高|又湿|像蒸笼",
    "遮阳": r"好晒|太阳晒|太晒|阳光刺眼|西晒",
    "安静": r"好吵|太吵|吵死|有点吵|安静点",
    "净化": r"空气质量差|灰尘多|好多灰|空气很差",
    "调亮": r"看不清|光线不足|不够亮|光线(?:不好|差)|黑乎乎|黑漆漆|黑咕隆咚|昏暗|"
          r"(?:好|太|有点儿?|有些|这么|那么|非常|很|真|特别|感觉|觉得|光线|屋里|房间|这里|又|还|也|^)(?:黑|暗)(?!色|屏|眼圈)",
    "柔光": r"灯光刺眼|光线太强",
}
GOALS = set(PATTERNS) | {"换气"} | needs.ACTIVITIES
CONDITIONAL = re.compile(r"不要|先不|不想|不太|不再|不热|不冷|不闷|不臭|没有|没那么|不需要|先别|暂不|取消|假如|等下|之后|以后|一会|定时|预约|计划|历史|记录|昨天|之前|刚才|什么时候|能否|检查一下|什么模式|多少|几度|是否|有没有|状态|开着|关着|开没开|[0-9]|[一二三四五六七八九十]+度")


def goals_for(q,intent):
    detected = {goal for goal,pattern in PATTERNS.items() if re.search(pattern,q)}
    if not commands.inspection(q) and not re.search(r"扫地机|状态|查|如何|为什么|怎么|提醒|定时|多少|记录|开灯|关灯",q):
        detected.update(needs.activity_goals(q))
    air = commands.AIR_REQUEST.search(q) or commands.ODOR.search(q) or commands.STUFFY.search(q)
    if air or intent and intent.intent=="通风" and not detected:
        detected.add("换气")
        if re.search(r"开(?:一下|个|下)?灯|补光",q):
            detected.add("调亮")
    proposed = set(intent.text.split("+")) if intent and intent.intent=="方案" else set()
    if not proposed.issubset(GOALS):
        proposed = set()
    # Sleep has a wider default scope. Never infer it solely from model output.
    if "睡眠" in detected:
        return ("睡眠",)
    proposed.discard("睡眠")
    if detected:
        # Supplement a comfort plan only with compatible actions.
        if "降温" in detected:
            detected.update(proposed & {"遮阳","除湿"})
        if "换气" in detected:
            detected.update(proposed & {"净化"} if "降温" in detected else set())
    elif not commands.inspection(q) and not re.search("怎么|为什么|[开关]|运行|执行|设置|调到|查|谁|吗",q):
        detected = proposed
    return tuple(sorted(detected))


def reading(v,rid,key):
    return v.get("environment",{}).get(rid,{}).get(key,{}).get("value")


def lamp_setting(v,d,brighter):
    on,old=d["values"].get("power"),d["values"].get("brightness")
    if not needs.usable(d) or type(on) is not bool or type(old) is not int:
        return None
    pref=v["keeper"].get("presets",{}).get(d["id"],{}).get("brightness")
    if brighter and (not on or old<100):
        return min(100,max(pref or 0,old+10 if on else max(50,old)))
    if not brighter and on and old>5:
        return max(5,min(old-10,pref if pref is not None else old))
    return None


def light_status(lamps,brighter):
    if not lamps:
        return "没有可见的灯，建议用墙壁开关开灯，或先用手电筒补光。" if brighter else "没有可见的灯可以调暗。"
    if all(d["level"]!=2 for d in lamps):
        return "当前账号只能查看灯光，无法调节。"
    if any(uncertain(d) or "brightness" not in d["values"] or "power" not in d["values"]
           for d in lamps if d["level"]==2):
        return "灯具离线或状态待核实，暂时无法调节。"
    return "可调灯光已达到最大亮度。" if brighter else "可调灯具已经关闭或亮度很低。"


def offer_lamp(v,reply,ids):
    if v["role"] not in ("owner","admin") or not ids or len(ids)!=1:
        return
    rid=next(iter(ids))
    if not any(d["room"]==rid and d["kind"] in LIGHTS for d in v["devices"]):
        reply["addLampRoom"]=rid


def lighting(v,q,focus,reply,verify=False):
    """Suggest a specific lamp in each possible room, without assuming the user's location."""
    ids,_ = commands.room_scope(v,q)
    rooms = {r["id"]:r["name"] for r in v["rooms"] if ids is None or r["id"] in ids}
    lamps = [d for d in v["devices"] if d["kind"] in LIGHTS and d["room"] in rooms
             and (not focus or d["id"]==focus)]
    named = [d for d in lamps if d["name"] in q]
    if named:
        lamps = named
    if not lamps:
        room = next(iter(rooms.values())) if ids and len(rooms)==1 else "这里"
        offer_lamp(v,reply,ids)
        return dict(reply,answer=room+light_status(lamps,True))
    options = []
    for d in lamps:
        s = d["values"]
        level=lamp_setting(v,d,True)
        if level is None:
            continue
        verb = "调亮" if s["power"] else "打开"
        options.append((d,level,f"{verb}{d['name']}至 {level}%"))
    if not options:
        return dict(reply,answer=light_status(lamps,True)+"可以用台灯补光，或在白天拉开窗帘。")
    # Prefer an already lit lamp. Avoid turning on several rooms to resolve one complaint.
    options.sort(key=lambda item:not item[0]["values"]["power"])
    if ids is None and not focus and not named:
        by_room = {}
        for option in options:
            by_room.setdefault(option[0]["room"],option)
        if len(by_room)>1:
            options = list(by_room.values())
    if len(options)>1 or verify:
        multi = len({d["room"] for d,_,_ in options})>1
        prompt = "你在哪个房间？" if multi else "要我帮你调哪盏灯？" if len(options)>1 else "请核对房间和灯具。"
        tip = "可以先调亮已经开着的灯。" if options[0][0]["values"]["power"] else "建议先开一盏灯补光。"
        return dict(reply,answer=tip+prompt,choices=[d["id"] for d,_,_ in options],
                    choiceLabels={d["id"]:label for d,_,label in options})
    d,level,label = options[0]
    draft = commands.preview(v,f"打开它并调到{level}%",d["id"])
    if not draft or not draft.get("ticket"):
        return draft or dict(reply,answer="这盏灯暂时无法调节，请检查开关。")
    where = rooms[d["room"]]
    sensor = next((s for s in v["devices"] if s["room"]==d["room"] and not uncertain(s)
                   and "lux" in s["values"]),None)
    note = f"{where}的{sensor['name']}测得 {sensor['values']['lux']:g} lux，室内其他位置的亮度可能不同。" if sensor else ""
    draft.update(answer=f"要不要我帮你{label}？"+("\n"+note if note else ""),confirmLabel=label)
    return draft


def build(v,recipe):
    goals,room_ids = recipe
    if goals=="建议":
        tips={t["key"]:t for t in v["keeper"]["advice"]}
        devices={d["id"]:d for d in v["devices"]}
        targets=[]
        for key in room_ids:
            tip=tips.get(key)
            require(tip and tip["values"] and tip.get("goal"),"环境建议已变化，请重新查看。",409)
            targets.append(commands.target(v,devices[tip["device"]],tip["values"]))
        return targets,[]
    if goals=="分区":
        names={r["id"]:r["name"] for r in v["rooms"]}
        targets,notes,missing=[],[],[]
        capabilities=needs.inventory(v)
        for rid,part in room_ids:
            if not capabilities.get(rid,set()).intersection(part) and "换气" not in part:
                missing.append(names.get(rid,"原房间"))
                continue
            actions,reasons=build(v,(part,(rid,)))
            targets.extend(actions)
            if not actions and not reasons:
                reasons=["暂时无需调整。"]
            if reasons:
                name=names.get(rid,"原房间")
                text="".join(reasons)
                notes.append(text if text.startswith(name) else name+" · "+text)
        if missing:
            notes.append("、".join(missing)+"没有能完成相应需求的可控设备，已跳过。")
        return targets,notes
    sleep = "睡眠" in goals
    rooms = {r["id"]:r for r in v["rooms"] if r["id"] in room_ids}
    devices = [d for d in v["devices"] if d["room"] in rooms]
    usable = [d for d in devices if needs.usable(d)]
    prefs = v["keeper"].get("presets",{})
    notes,targets = [],[]
    if sleep:
        if warning:=bedtime_checks(v):
            notes.append(warning)
    elif set(goals) & {"降温","升温","除湿","换气"}:
        for rid,r in rooms.items():
            readings = []
            for key,label,unit in [("air","室温","℃"),("humidity","湿度","%")]:
                val = reading(v,rid,key)
                if val is not None:
                    readings.append(f"{label} {val:g}{unit}")
            if readings:
                notes.append(r["name"]+"当前"+"，".join(readings)+"。")

    def propose(d,values):
        if all(d["values"].get(k)==x for k,x in values.items()):
            return
        check(d["kind"],values)
        targets.append(commands.target(v,d,values))

    if sleep:
        ready = []
        for d in usable:
            rid,kind = d["room"],d["kind"]
            room = rooms[rid].get("kind",rooms[rid]["name"])
            pref = prefs.get(d["id"],{})
            on = d["values"].get("power")
            if room in ("客厅","卧室") and on and kind in (*LIGHTS,"tv","speaker") and kind!="night":
                propose(d,dict(power=False))
            elif room in ("卧室","客厅") and kind=="curtain":
                if d["values"].get("curtain")==0:
                    ready.append(rooms[rid]["name"]+"窗帘已合上")
                else:
                    propose(d,dict(curtain=0))
            elif room=="卧室" and kind=="night":
                brightness = pref.get("brightness",15)
                if not on or d["values"].get("brightness",0)>brightness:
                    propose(d,dict(power=True,brightness=brightness))
                elif "brightness" in d["values"]:
                    ready.append(f'{d["name"]}已开至 {d["values"]["brightness"]}%')
            elif room=="卧室" and kind=="airConditioner" and on and "target" in pref:
                propose(d,dict(target=pref["target"]))
        if ready:
            notes.append("，".join(ready)+"，无需重复调整。")
        return targets,notes

    def first(kind):
        return next((d for d in usable if d["kind"]==kind),None)

    if needs.WORK.intersection(goals):
        lamps=[d for d in usable if d["kind"] in LIGHTS and "brightness" in d["values"]]
        if lamps:
            lamp=min(lamps,key=lambda d:(d["kind"]!="readingLamp",d["kind"]=="night",
                                         not d["values"].get("power")))
            state=lamp["values"]
            saved=prefs.get(lamp["id"],{}).get("brightness")
            target=saved if saved is not None else 75
            if state.get("power"):
                target=max(target,state["brightness"]+(10 if "调亮" in goals else 0))
            target=min(100,max(target,10))
            propose(lamp,dict(power=True,brightness=target))
            notes.append(("按个人偏好，" if target==saved else "")+f'优先用{lamp["name"]}补光至 {target}%，保留其他灯光。')
        else:
            notes.append("这里没有可调节的照明设备，建议先在光线好的位置就坐。")
    for goal,kind,values in [("音乐","speaker",dict(power=True,playing=True)),
                             ("清洁","robotVacuum",dict(cleaning=True)),("观影","tv",dict(power=True))]:
        if goal not in goals:
            continue
        if d:=first(kind):
            volume=prefs.get(d["id"],{}).get("volume")
            if kind in ("speaker","tv") and volume is not None and "安静" not in goals:
                values["volume"]=volume
                notes.append(f'按个人偏好将{d["name"]}音量设为 {volume}。')
            propose(d,values)
        else:
            notes.append("这里没有可用于"+goal+"的在线可控设备。")

    if set(goals) & {"降温","升温","除湿"}:
        ac = first("airConditioner")
        linked = needs.comfort(v,ac) if ac else None
        if ac is None:
            notes.append("这个房间没有可用的空调。"+("排风扇只能换气，不能直接制冷。" if "降温" in goals and
                         "换气" in goals and first("exhaustFan") else ""))
        elif linked and linked["enabled"] and (linked["status"]=="调节中" or linked["status"].startswith("冲突暂停")):
            notes.append(f'「{linked["name"]}」{linked["status"]}，保留现有温控，不重复下发空调指令。')
        else:
            state = ac["values"]
            pref = prefs.get(ac["id"],{})
            if "降温" in goals or "升温" in goals:
                cool = "降温" in goals
                mode = "制冷" if cool else "制热"
                current = reading(v,ac["room"],"air")
                temp,source = needs.climate_target(v,ac,cool,current)
                suggested=temp
                if temp is not None and current is not None:
                    temp = min(temp,math.ceil(current)-1) if cool else max(temp,math.floor(current)+1)
                if temp is not None:
                    temp = max(16,min(30,temp))
                if temp is None:
                    notes.append(source)
                elif state.get("power") and state.get("acMode")==mode and (
                        state["target"]<=temp if cool else state["target"]>=temp):
                    notes.append(f"{ac['name']}已经在{mode}，目标温度为 {state['target']}℃。")
                elif current is not None and (current<=temp if cool else current>=temp):
                    notes.append("当前读数已达到空调可调范围的边界，建议先核实室温。")
                else:
                    values = dict(power=True,acMode=mode,target=temp)
                    if "fan" in pref:
                        values["fan"] = pref["fan"]
                    propose(ac,values)
                    if temp==suggested and source!="默认建议":
                        notes.append(source+"。" if "室内" in source else f"按{source}，建议设为 {temp}℃。")
                if "除湿" in goals:
                    notes.append(f"空调不能同时使用两种模式，建议先{mode}。")
            else:
                propose(ac,dict(power=True,acMode="除湿"))
            if any(d["values"].get("contact") is True for d in devices if not uncertain(d)):
                notes.append("有门窗开着，开空调前请先检查。")
    if "遮阳" in goals or "降温" in goals and any(
            d["values"].get("lux",0)>=10000 for d in devices if not uncertain(d)):
        if shade:=first("curtain"):
            propose(shade,dict(curtain=0))
        else:
            notes.append("可以手动拉上窗帘遮阳。")
    if "换气" in goals:
        fans = [d for d in usable if d["kind"]=="exhaustFan"]
        if any(d["values"].get("power") for d in fans):
            notes.append("排风扇已经开启。")
        elif len(fans)==1 and fans[0]["values"].get("power") is False:
            propose(fans[0],dict(power=True))
        else:
            notes.append("没有可直接选用的换气设备。"+commands.window_advice(v,room_ids,"换气"))
            if "降温" in goals or "升温" in goals:
                notes.append("建议先通风，再关窗使用空调。")
    if "净化" in goals or "换气" in goals and not first("exhaustFan"):
        if cleaner:=first("purifier"):
            state = cleaner["values"]
            if not state.get("power"):
                propose(cleaner,dict(power=True))
            elif state["fan"]<3:
                propose(cleaner,dict(fan=state["fan"]+1))
            notes.append("净化器只能辅助过滤空气，不能换气。")
    if "安静" in goals:
        for d in usable:
            if d["kind"] in ("speaker","tv") and d["values"].get("power"):
                propose(d,dict(volume=max(0,d["values"]["volume"]-10)))
    if ("调亮" in goals or "柔光" in goals) and not needs.WORK.intersection(goals):
        brighter = "调亮" in goals
        lamps=[d for d in devices if d["kind"] in LIGHTS]
        before=len(targets)
        for d in lamps:
            level=lamp_setting(v,d,brighter)
            if level is not None:
                propose(d,dict(power=True,brightness=level))
        if len(targets)==before:
            notes.append(light_status(lamps,brighter))
    return targets,notes


def sleep_menu(v,question,targets,notes,room_ids,choice):
    scenes = [i for i in keeper_scenes.matches(v,"",None,room_ids,("睡眠",))
              if i["rule"]["mode"] in (None,"夜晚")]
    if not choice:
        return keeper_scenes.menu(v,scenes,question,targets,notes)
    if choice=="devices":
        return None
    item = next((s for s in scenes if "scene:"+s["id"]==choice),None)
    require(item,"该睡前场景已变化或暂不可用，请重新选择。",409)
    preview = commands.confirmable(v,"","",commands.scene_plan(v,item))
    if notes:
        preview["answer"] += "\n"+notes[0]
    return preview


def propose(v,question,focus,intent,sleep_choice=""):
    q = commands.compact(question)
    if commands.WINDOW_REQUEST.search(q) or commands.GAS.search(q):
        return None
    if re.search(r"打开|关掉|关闭|启动|执行|运行|调到|调成|调高|调低|调亮|调暗|设置|偏好|喜欢的|只开",q):
        return None
    # “有没有觉得” expresses a perception, unlike “有没有灯开着”.
    q = re.sub(r"(?:你)?(?:有没有|是不是|会不会|不)?(?:也)?(?:觉得|感觉到?)","",q)
    # A duration attached to an activity is not a request to schedule it later.
    q = re.sub(r"(看|听|读|玩|刷|追|学)(?:一?会儿?|一阵子?)(?:的)?(?=电影|剧|电视|书|小说|歌|音乐|游戏)",r"\1",q)
    q = re.sub(r"看看(?=电影|剧|电视|书|小说)","看",q)
    general=not focus and not sleep_choice and re.search(r"综合改善|舒服一?点|舒适一?点|改善.{0,6}环境",q) and not (
            commands.inspection(q) or commands.restricted(q) or CONDITIONAL.search(q) or re.search("别|不|没|除外|除了",q))
    goals = goals_for(q,intent)
    if len(goals)>1 and re.search(r"别|不要|不想|不必|先不|不用|取消|不闷|不黑|不暗|不热",q):
        return dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[],
                    answer="先保持当前状态。请只说需要调整的项目，或直接指定设备。")
    if sleep_choice and goals!=("睡眠",):
        return None
    need=needs.analyze(v,q,goals,goals_for)
    reply=dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    immediate = not (commands.restricted(q) or commands.inspection(q) or CONDITIONAL.search(q)
                     or re.search(r"不(?!清|足|够亮)|没|别|取消|等会|稍后|上次|已经|刚刚|明早|晚上.*点|是什么|为什么|怎么|如何|"
                                  r"看完|结束了|看过|最近|上周|前天|下周|哪天|几点|[二两三四五六七八九十]+点|一点钟|"
                                  r"确认|检查|提醒|查询|开灯|关灯|关上|拉上|拉开|调节|调整|切换到|进入|开启|关机|开机|开一下|关一下",q))
    multi=need.whole or len(need.rooms or ())>1
    if (goals or general) and not focus and immediate:
        if need.rooms==():
            return dict(reply,answer="无法确定房间范围。请分别说明，例如「客厅太热，主卧太暗」。")
        if multi and not need.whole and not re.search(r"都|各个|全部|所有|每个|一起|两间",q):
            for word in ("卧室","卧房","卫生间","洗手间","厕所","浴室"):
                if word not in q:
                    continue
                options,_=commands.room_scope(v,word)
                if options and len(options)>1 and not any(r["name"] in q for r in v["rooms"] if r["id"] in options):
                    return dict(reply,answer="这里有多个匹配的房间，想调整哪一间？",needsRoom=True,
                                roomOptions=sorted(options),roomWord=word)
    if general:
        return improve(v,q)
    if goals==("睡眠",) and re.search(r"不想|不要|不打算|还不|不准备|睡不着|先不|暂不|没想|取消",q):
        return dict(reply,answer="好的，先保持现在的状态。")
    if goals==("调亮",) and re.search(r"不要|不用|先别|不想|不必|不再|不太|没那么|不黑|不暗|取消",q):
        return dict(reply,answer="好的，保持当前灯光。")
    if goals and (multi or needs.ACTIVITIES.intersection(goals)) and not immediate:
        if commands.inspection(q) or re.search(r"最近|上次|刚才|记录|查询|检查",q):
            return None
        return dict(reply,answer="暂时没有调整设备。请说明现在需要改善的房间和目标。")
    if immediate and not focus and goals!=("睡眠",):
        menu=scene_options(v,need,question,q,intent)
        if menu:
            return menu
        if (not goals and set(topics(q)) - GOALS - {"离家","回家","度假"} and
                re.search(r"想|准备|打算|我要|来一|咱们",q)):
            return dict(reply,answer="暂时没有匹配的可用场景。你想单独调整哪些设备？")
    if not goals or goals==("换气",) and not need.whole:
        return None
    if goals==("调亮",) and not multi and not re.search(r"亮度|照度|开着|开没开|几盏|哪些|多少|查一下|是否开启|状态|有没有灯",q):
        if commands.restricted(q) or CONDITIONAL.search(q):
            return dict(reply,answer="暂时没有调整灯光。需要现在补光时，请告诉我房间名。")
        if not focus and intent and intent.intent=="控制":
            requested,_ = commands.room_scope(v,q)
            rewritten,_ = commands.room_scope(v,intent.text)
            if requested is not None and rewritten and not rewritten.issubset(requested):
                return lighting(v,q,focus,reply,verify=True)
        return lighting(v,q,focus,reply)
    if focus or commands.restricted(q) or CONDITIONAL.search(q) or commands.inspection(q.rstrip("?")):
        return None
    return plan_need(v,need,question,sleep_choice)


def scene_options(v,need,question,q="",intent=None,origin=""):
    # Never replace several distinct requests with a scene that solves only one.
    if need.tasks or needs.conflict(need.goals):
        return None
    items=list(keeper_scenes.matches(v,q,intent,need.rooms,need.goals))
    if len(need.goals)>1:
        items=[i for i in items if set(need.goals).issubset(keeper_scenes.occasions(i))]
    if need.rooms and len(need.rooms)>1:
        locations={d["id"]:d["room"] for d in v["devices"]}
        items=[i for i in items if set(need.rooms)=={locations[a["device"]] for a in i["rule"]["actions"]}]
    if items:
        return keeper_scenes.menu(v,items,question,origin=origin)


def improve(v,q):
    reply=dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    ids,_=commands.room_scope(v,q)
    if ids is None:
        ids={r["id"] for r in v["rooms"]}
        if not needs.WHOLE.search(q):
            return dict(reply,answer="想改善哪个房间的环境？",needsRoom=True,roomOptions=list(ids))
    need,keys=needs.from_advice(v,ids)
    if not keys:
        return dict(reply,answer="当前没有待处理的环境调节建议。可以直接告诉我哪里太热、太暗或太闷。")
    if len(keys)==1:
        if menu:=scene_options(v,needs.Need(need.goals,need.rooms),q,origin=keys[0]):
            return menu
    return plan_need(v,need,q,advice_keys=keys)


def plan_need(v,need,question="",sleep_choice="",origin="",advice_keys=()):
    reply=dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    goals=need.goals
    sleep=goals==("睡眠",)
    ids=need.resolve(v)
    if not sleep and need.rooms is None and len(ids)>1:
        return dict(reply,answer="你想调整哪个房间？也可以选择全屋。",needsRoom=True,roomOptions=list(ids))
    if not sleep and not ids:
        if need.rooms is None:
            return dict(reply,answer="暂时没有匹配的可用场景或设备。可以告诉我具体房间，看看有哪些替代办法。",needsRoom=True)
        return dict(reply,answer="还不能确定每个房间的需求。请分别说明，例如「客厅太热，主卧太暗」。")
    tasks=dict(need.tasks) if need.tasks else {rid:goals for rid in ids}
    if any(needs.conflict(part) for part in tasks.values()):
        return dict(reply,answer="同一房间的调整方向有冲突，你希望先改善哪一项？")
    recipe=("建议",advice_keys) if advice_keys else need.recipe(ids)
    targets,notes=build(v,recipe)
    if sleep:
        menu=sleep_menu(v,question,targets,notes,need.rooms,sleep_choice)
        if menu:
            return menu
    else:
        reply.update(need=need.summary(v,ids),relatedRules=needs.related_rules(v,tasks))
        if "调亮" in goals:
            offer_lamp(v,reply,ids)
        if needs.ACTIVITIES.intersection(goals):
            notes.insert(0,"暂时没有匹配的完整场景，已按房间内可用设备规划。")
    if not targets:
        headline = "睡前检查完成，目前没有需要调整的可控设备。" if sleep else "目前没有需要执行的设备调整。"
        return dict(reply,answer="\n".join([headline,*notes]))
    action = commands.Plan(targets,recipe=recipe,origin=origin)
    draft = commands.confirmable(v,question,"",action)
    if not sleep:
        draft.update(need=reply["need"],relatedRules=reply["relatedRules"])
        if "addLampRoom" in reply:
            draft["addLampRoom"]=reply["addLampRoom"]
    if sleep:
        headline = "要不要我帮你准备睡眠环境？"
    elif advice_keys:
        headline="根据当前环境整理了以下建议，请核对后选择要执行的项目。"
    elif len(ids)>1:
        headline = f"可以调整 {len({t['room'] for t in targets})} 个房间的 {len(targets)} 台设备，请勾选要执行的项目。"
    else:
        labels = []
        for t in targets:
            values = t["values"]
            verb = "调节"
            if "curtain" in values:
                verb = "拉上"
            elif values.get("power") and not t["before"].get("power"):
                verb = "打开"
            elif "fan" in values and "acMode" not in values:
                verb = "调高"
            labels.append(verb+t["name"]+("的风速" if verb=="调高" else ""))
        headline = "要不要我帮你"+"、".join(labels)+"？"
    draft["answer"] = "\n".join([headline,*notes])
    draft["confirmLabel"] = "确认调整" if len(targets)==1 else "全部执行"
    if len(targets)>1 or sleep or len(ids)>1:
        draft["selected"] = [t["id"] for t in targets]
        if v["keeper"].get("learning"):
            with transaction(False) as db:
                saved = db.rows("""SELECT e.device,e.result FROM keeper_selections s
                    JOIN json_each(s.events) item JOIN events e ON e.id=item.value AND e.home=s.home
                    WHERE s.home=? AND s.uid=? AND s.context=?""",v["houseId"],v["uid"],context(action))
            if saved and all(e["result"]=="成功" and e["device"] in draft["selected"] for e in saved):
                draft["selected"] = [e["device"] for e in saved]
                draft["answer"] += "\n已按你上次成功执行的选择勾选，可以随时调整。"
    return draft


def context(action):
    return json.dumps([action.recipe,sorted(t["id"] for t in action.targets)])


def remember(db,v,action,events):
    if action.recipe and len(action.targets)>1 and v["keeper"].get("learning"):
        db.execute("INSERT OR REPLACE INTO keeper_selections VALUES(?,?,?,?)",
                   (v["houseId"],v["uid"],context(action),json.dumps(events)))


def observation(v,t,event):
    """Use only the member's visible measurements, captured immediately before dispatch."""
    d = next(d for d in v["devices"] if d["id"]==t["id"])
    rid,kind = d["room"],d["kind"]
    if kind=="exhaustFan" and t["values"].get("power"):
        return dict(event=event,device=d["id"],room=rid,metric="odor")
    if kind=="airConditioner" and t["values"].get("power",d["values"]["power"]):
        mode = t["values"].get("acMode",d["values"]["acMode"])
        metric = "humidity" if mode=="除湿" else "air"
        before = reading(v,rid,metric)
        direction = 1 if mode=="制热" else -1
    elif kind in LIGHTS and "brightness" in t["values"]:
        sensor = next((s for s in v["devices"] if s["room"]==rid and not uncertain(s)
                       and "lux" in s["values"]),None)
        if not sensor:
            return None
        metric,before = "lux",sensor["values"]["lux"]
        direction = 1 if not d["values"]["power"] or t["values"]["brightness"]>d["values"]["brightness"] else -1
    else:
        return None
    if before is not None:
        return dict(event=event,device=d["id"],room=rid,metric=metric,before=before,direction=direction,
                    source=sensor["id"] if metric=="lux" else None)
