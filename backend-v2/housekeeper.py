"""V2 household answers and confirmation of explicitly requested actions."""
import os
import re
from datetime import datetime
from fastapi import APIRouter, Request
from pydantic import Field, StrictBool
import keeper_models
import keeper_commands
import keeper_context
import keeper_dialogue
import keeper_intent
import keeper_planner
import keeper_scenes
from keeper_needs import Need
import keeper_queries
from backend.services.assistant_chat import answer_from_facts, MAX_QUESTION
from base import Input, require
from db import transaction
from environment import zone
from homes import snapshot
from catalog import describe, LIGHTS
from departure import checks, uncertain

router = APIRouter(prefix="/api/homes/{home}/housekeeper")


class Question(Input):
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    history: list[keeper_intent.Turn] = Field(default_factory=list,max_length=3)
    suggestion: str = Field(default="",max_length=100)
    focus: str = Field(default="", max_length=64)
    sleepChoice: str = Field(default="",max_length=80,pattern=r"^(?:devices|scene:[a-zA-Z0-9_-]+)?$")


def current(request, home):
    with transaction(False) as db:
        view = snapshot(db, request)
    require(view["houseId"] == home, "家庭已切换，请刷新", 409)
    return view


def scope(v):
    return (v["uid"], v["role"], [(d["id"], d["level"]) for d in v["devices"]],
            [(r["id"],r["enabled"],r["rule"]) for r in v["rules"] if r["rule"]])


def matching(devices, rooms, question):
    room_ids = {rid for rid, name in rooms.items() if rid != "whole" and name in question}
    candidates = [d for d in devices if not room_ids or d["room"] in room_ids]
    named = [d for d in candidates if d["name"] in question]
    if named:
        return [d for d in named if not any(d["name"] != n["name"] and d["name"] in n["name"] for n in named)]
    return candidates


def line(title, detail="", status="", *, device=None, attention=False):
    """Build display fields from facts, never from generated prose."""
    return dict(title=title, detail=detail, status=status, device=device, attention=attention)


def conclusion(text):
    # Sources are already shown separately, with their verified records.
    text = re.sub(r"(?:依据|引用|来源)?[：:]?\s*[\[（(]?\s*evidence(?:\s*id)?\s*[#：:]?\s*\d+(?:\s*[,，、]\s*\d+)*\s*[\]）)]?", "", text, flags=re.I)
    text = re.sub(r"^(?:回答|结论|摘要|答)[：:]\s*", "", text.strip().replace("**", ""))
    text = text.rstrip("。；; ")
    if not text or len(text) > 100 or re.search(r"evidence|^\s*#|[\r\n]", text, re.I):
        return ""
    return text if text.endswith(("！","？")) else text+"。"


def direct(v, question, rooms):
    def mentions(*words):
        return any(word in question for word in words)

    departure = mentions("出门", "离家", "外出")
    if departure:
        keys = {"locks", "openings", "lights", "offline"}
    elif mentions("离线", "断开", "掉线", "不在线"):
        keys = {"offline"}
    elif "灯" in question and mentions("开", "关", "亮", "灭") and not mentions("亮度", "色温"):
        keys = {"lights"}
    elif mentions("门", "窗", "锁") and not mentions("窗帘", "亮度", "色温"):
        keys = {"locks", "openings"} if "门" in question or "锁" in question else {"openings"}
    else:
        return None

    devices = v["devices"] if departure else matching(v["devices"], rooms, question)
    if keys == {"offline"} and "灯" in question:
        devices = [d for d in devices if d["kind"] in LIGHTS]
    lookup = {d["id"]: d for d in devices}
    groups = [g for g in (v["departure"] if departure else checks(devices)) if g["key"] in keys]
    summaries = [g["summary"] if g["summary"].startswith("无可见")
                 else g["title"]+"："+g["summary"] for g in groups]
    summary = "；".join(summaries)+"。"
    only_alerts = departure or (keys == {"lights"} and mentions("哪些", "哪几", "哪盏")
                                and mentions("亮", "开着", "没关", "未关"))
    details = {}
    labels = {}
    warnings = set()
    for group in groups:
        for item in group["items"]:
            if item["attention"] or not only_alerts:
                did, status = item["id"], item["status"]
                details.setdefault(did, []).append(group["title"] + " " + status)
                values = labels.setdefault(did, [])
                if not any(status in previous for previous in values):
                    values.append(status)
                if item["attention"] and (group["key"] != "lights" or "待核实" in status):
                    warnings.add(did)
    evidence = []
    rows = []
    for did, statuses in details.items():
        d = lookup[did]
        room = rooms.get(d["room"], "未分配")
        evidence.append(f'{room} · {d["name"]}，{"、".join(statuses)}')
        rows.append(line(d["name"], room, " · ".join(labels[did]), device=did, attention=did in warnings))
    rows.sort(key=lambda row:not row["attention"])
    if departure:
        headline = f"有 {len(rows)} 台设备需要留意。" if rows else "可见设备中未发现需要处理的项目。"
        if not devices:
            headline = "没有可见设备，无法完成出门检查。"
        elif not rows and any(not g["items"] for g in groups if g["key"] in ("locks","openings")):
            headline = "门锁或门窗信息不全，请出门前自行确认。"
    elif keys == {"lights"} and only_alerts and rows and not warnings:
        headline = f"有 {len(rows)} 盏灯还亮着。"
    elif keys == {"offline"} and devices and not rows:
        headline = "查询范围内的设备都在线。"
    else:
        headline = summary
    if mentions("帮我关", "帮我开", "帮我锁", "关掉") or question.startswith(("关闭","打开","锁上")):
        headline = "仅查询状态，未执行操作。" + headline
    return dict(answer=headline + ("\n"+summary if departure else ""), rows=rows, evidence=evidence,
                devices=[dict(id=did, status="、".join(statuses)) for did, statuses in details.items()],
                mode="fallback", stamp=v["clock"]["stamp"])


def guard_text(v):
    guard = v["keeper"]["guard"]
    tz = zone(v["home"]["zone"])
    def at(stamp):
        return datetime.fromtimestamp(stamp, tz).strftime("%m月%d日 %H:%M:%S")

    since = "（"+at(guard["since"])+" 起）" if guard["since"] is not None else ""
    label = "手动巡检未开启" if v["role"]=="member" and guard["phase"]=="未开启" else guard["phase"]
    text = label + since + "。\n" + guard["detail"]
    if "recoveredAt" in guard:
        text += f'\n上次在 {at(guard["interruptedAt"])} 暂停，{at(guard["recoveredAt"])} {guard["recovery"]}。'
    return text


def guard_report(row):
    return row["summary"].startswith(("守护", "人数读数已恢复", "成员状态已确认"))


def recent_brief(text):
    """Live counters, warnings and the upcoming plan already have their own fields."""
    if re.search(r"守护|巡检|在线|离线|亮着|盏灯|设备总数|全部设备|所有设备|下个计划|"
                 r"暂无异常|无异常|没有异常|一切正常|设备正常运行|目前|当前|正在运行|开着|已开启|已关闭",text):
        return False
    return bool(re.search(r"操作|执行|完成|成功|失败|跳过|拒绝|超时|调节|调整|切换|触发|接入|移除|设置|修改",text))


def facts(v, question, rooms, category, focus="", normalized=""):
    now = v["clock"]["stamp"]
    tz = zone(v["home"]["zone"])
    def when(stamp):
        return datetime.fromtimestamp(stamp, tz).strftime("%m月%d日 %H:%M")

    devices = v["devices"]
    evidence = []

    rows = {}
    def add(kind, text, row):
        key = str(len(evidence)+1)
        evidence.append(dict(id=key, type=kind, text=text))
        rows[key] = row

    lights = [d for d in devices if d["kind"] in LIGHTS and not uncertain(d)
              and type(d["values"].get("power")) is bool]
    metrics = dict(可见设备=len(devices), 在线设备=sum(not d["issue"] for d in devices),
                   灯具待核实=sum(d["kind"] in LIGHTS for d in devices)-len(lights),
                   亮灯数=sum(d["values"]["power"] for d in lights))
    targets = keeper_queries.select_devices(v,question,normalized,focus) if category in ("device","activity") else devices
    if targets is None and category=="device" and question:
        targets = []
    if targets is None:
        targets = matching(devices, rooms, question)
    if focus:
        targets = [d for d in targets if d["id"] == focus]
    if category == "device" and "灯" in question:
        targets = [d for d in targets if d["kind"] in LIGHTS]
    for d in targets if question else ():
        room = rooms.get(d["room"], "未分配")
        issue = uncertain(d)
        readings = describe(d["values"]) or "暂无读数"
        detail = issue or "在线，" + readings
        add("device", f'{room} · {d["name"]}，{detail}',
            line(d["name"], room if issue else room+" · "+readings, issue or "在线",
                 device=d["id"], attention=bool(issue)))
    desk = v["keeper"]
    visible = {d["id"]:d for d in devices}
    for item in desk["plans"] if question else ():
        if "今天" in question and when(item["stamp"])[:6] != when(now)[:6]:
            continue
        paused = desk["watch"] and item["id"] not in desk["allowed"]
        note = "（跳过下次）" if item["skip"] else "（巡检期间暂停）" if paused else ""
        add("plan", item["name"] + " · " + when(item["stamp"]) + note,
            line(item["name"], when(item["stamp"]), note.strip("（）") or "待执行", attention=bool(note)))
    for text in desk["reminders"]:
        add("reminder", text, line(text, status="重要", attention=True))
    for item in desk["alerts"]:
        d = visible[item["id"]]
        status = item.get("level","一般")+" · "+item["status"]
        add("reminder", d["name"] + " · " + status,
            line(d["name"], rooms.get(d["room"], "未分配"), status, device=d["id"], attention=True))
    failed = any(word in question for word in ("失败", "超时", "未成功", "没成功", "没执行"))
    start = now - 86400
    if "今天" in question:
        start = datetime.fromtimestamp(now, tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if desk["watch"] and "离家" in question:
        start = desk["watch"]["started"]
    events = []
    # A scene run and its device logs describe one operation in the brief.
    # Keep all individual entries when the user explicitly asks for history.
    runs = {r["id"] for r in v["reports"] if "id" in r} if not question else set()
    for row in v["reports"]:
        if not question and guard_report(row):
            continue
        if "守护" in question and not guard_report(row):
            continue
        if focus or len(targets) != len(devices):
            continue
        if not failed or row["result"] == "请留意":
            events.append((row["stamp"], row["name"], row["summary"], row["result"], None))
    if "场景" not in question and "自动化" not in question and "守护" not in question:
        for row in v["logs"]:
            if row.get("run") in runs:
                continue
            if (focus or len(targets) != len(devices)) and not any(d["id"] == row["device"] for d in targets):
                continue
            if not failed or row["result"] not in ("成功","处理中","等待延时","移动中"):
                events.append((row["stamp"], row["name"], row["action"], row["result"],
                               row["device"] if row["device"] in visible else None))
    recent = sorted((e for e in events if start <= e[0] <= now+1), key=lambda e:e[0], reverse=True)
    seen=set()
    for stamp, name, action, result, did in recent[:10]:
        if not question and did:
            if did in seen:
                continue
            seen.add(did)
        add("activity", f"{when(stamp)} · {name} · {action} · {result}",
            line(name, when(stamp)+" · "+action, result, device=did, attention=result not in ("成功","完成","处理中","等待延时","移动中")))

    selected = [e for e in evidence if e["type"] == category]
    if not question:
        selected = [e for e in evidence if e["type"]=="activity"][:5]+[e for e in evidence if e["type"]=="reminder"][:5]
    selected = selected[:18]
    context = dict(家庭时间=when(now), 统计范围="当前账号可见设备，动态自"+when(start)+"起最近10条",
                   离家巡检=desk.get("guard",{}).get("phase","未开启"), **metrics)
    return context, selected, rows


def device_answer(device, question):
    name = device["name"]
    if reason := uncertain(device):
        return f"{name}：{reason}，当前状态待核实。"
    values = device["values"]
    keys = {"亮度":"brightness", "色温":"kelvin", "湿度":"humidity", "温度":"air", "音量":"volume",
            "照度":"lux", "光照强度":"lux", "光线强度":"lux"}
    requested = [key for word,key in keys.items() if word in question]
    if requested:
        if "air" in requested and "目标温度" in question:
            requested[requested.index("air")] = "target"
        if any(k not in values for k in requested):
            return f"{name}暂时没有所问属性的完整读数。"
        readings = describe({k:values[k] for k in requested})
        return f"{name}：{readings}。"
    if "power" in values:
        return name + ("当前已开启。" if values["power"] else "当前已关闭。")
    return f"{name}在线。" if values else f"{name}在线，暂无读数。"


def respond(request, home, question="", focus="", *, use_model=True, intent=None, prior_scope=None):
    v = current(request, home)
    if prior_scope is not None:
        require(scope(v)==prior_scope,"可见范围已变化，请重新提问",409)
    rooms = {r["id"]: r["name"] for r in v["rooms"]}
    rooms["whole"] = "全屋"
    if question and not focus:
        q = keeper_commands.compact(question)
        rest = keeper_context.after_weather(q)
        if rest != q:
            question = rest
            intent = None
        elif result := keeper_context.weather(v,q):
            return result
    category = next((k for k, words in [
        ("reminder", ("提醒", "守护", "巡检", "异常")), ("plan", ("定时", "计划", "安排", "预约")),
        ("activity", ("最近", "动态", "记录", "刚才", "失败", "超时", "发生", "执行", "操作", "离家之后"))]
        if any(w in question for w in words)), "device")
    history = "守护" in question and any(w in question for w in ("历史","记录","之前","上次","发生过","为什么","原因"))
    if history:
        category = "activity"
    elif intent and category=="device":
        category = {"守护":"reminder","计划":"plan","历史":"activity"}.get(intent.intent,category)
    if focus:
        require(any(d["id"] == focus for d in v["devices"]), "追问的设备不可用，请重新选择", 409)
    normalized = intent.text if intent and intent.intent != "推测" else ""
    if question and not focus:
        q = keeper_commands.compact(question)
        if result := keeper_context.indoor(v,q):
            return result
        if ((keeper_context.vague(q) or intent and intent.intent=="推测") and category=="device" and not keeper_commands.GAS.search(q)
                and not keeper_queries.state_request(v,q,focus) and not keeper_planner.goals_for(q,None)):
            return keeper_context.clarify(v,q,intent)
    if question and not focus and (check:=keeper_queries.room_check(v,question)):
        return check
    if not focus and (re.match(r"^(?:请|帮我|麻烦|那就|现在)*(?:执行|运行|启动|进入|切换到)",question)
                      or re.search("和|、",question) and re.search("打开|关闭|开启|关掉|开灯|关灯",question)):
        explicit = keeper_commands.preview(v,question,"")
        if explicit and explicit.get("ticket"):
            return explicit
    if question and (proposal:=keeper_planner.propose(v,question,focus,intent)):
        return proposal
    if question and (air:=keeper_commands.ventilation(v,question,focus,intent)):
        return air
    if question and (personal:=keeper_commands.personal(v,question,focus,intent.intent if intent else "")):
        return personal
    checking = keeper_commands.inspection(question)
    if question and (not intent or intent.intent in ("控制","场景") or focus and re.fullmatch(r"(?:打开|关闭)它",question)) and not checking:
        preview = keeper_commands.preview(v,question,focus,normalized if not intent or intent.intent=="控制" else "")
        if preview:
            return preview
    if category=="device" and question:
        question = question.replace("多亮","亮度").replace("多响","音量")
        if intent and intent.intent=="出门检查" and re.search("出门|外出|离家|出去|出发",question):
            return direct(v,"出门前检查",rooms)
        if not keeper_queries.state_request(v,question,focus):
            return keeper_context.clarify(v,question,intent)
        result = keeper_queries.power_answer(v,question,rooms,focus,intent)
        if result:
            return result
    if category == "device" and question and not focus:
        result = direct(v, question, rooms)
        if result:
            return result
    context, evidence, rows = facts(v, question, rooms, category, focus,normalized)
    mode = "fallback"
    cited = evidence
    guard = v["keeper"].get("guard")
    show_guard = guard and (category=="reminder" or history or
                            (not question and (guard["phase"]!="未开启" or "recoveredAt" in guard)))
    if not question:
        if not show_guard:
            evidence = [e for e in evidence if e["type"]=="activity"]
        cited = evidence
        if evidence:
            last=rows[evidence[0]["id"]]
            answer=f'最近操作 · {last["title"]} · {last["status"]}。'
        else:
            answer="近 24 小时暂无可见的操作记录。"
    elif not evidence:
        answer = {"plan":"没有可见的定时计划。", "reminder":"没有可见的守护提醒。",
                  "activity":"这段时间没有匹配的可见记录。", "device":"未找到可见的设备状态。"}[category]
    elif category == "device" and len(evidence) == 1:
        did = rows[evidence[0]["id"]]["device"]
        answer = device_answer(next(d for d in v["devices"] if d["id"] == did), question)
    else:
        count = len(cited)
        answer = {"plan":f"接下来的 {count} 项计划已按时间排列。",
                  "reminder":f"有 {count} 项提醒需要留意。",
                  "activity":f"最近有 {count} 条匹配的记录。" if count < 10 else "以下是最近的 10 条记录。",
                  "device":f"以下是 {count} 台设备的当前状态。"}[category]
    if show_guard:
        current_guard = guard_text(v)
        if history:
            answer = current_guard+"\n"+("以下为历史记录。" if evidence else answer)
        elif question:
            answer = current_guard+"\n"+(answer if evidence else "目前没有其他可见的设备提醒。")
        else:
            answer = current_guard
            cited = [e for e in evidence if e["type"]=="reminder"][:5]
            urgent = [item for item in v["keeper"]["alerts"] if item.get("level")=="紧急"]
            if urgent:
                answer += f'\n有 {len(urgent)} 项紧急提醒，请优先确认。'
        cited = [dict(id="guard",text=current_guard)] + cited
    elif use_model and os.getenv("QI_LOCAL_AI") == "1" and evidence and not (focus and category == "device"):
        prompt = "只写一句简短结论，直接回答问题，保留数值和单位。明细由页面展示，不要列清单或写引用编号。问题："+question
        if not question:
            context = {"家庭时间":context["家庭时间"]}
            prompt = ("只概括最近一次操作或场景的执行结果，限40字。记录是历史事件，不能推断当前开关状态。"
                      "不要复述设备数量、在线数、亮灯数、异常或计划。不写标题、分项或引用编号，evidenceIds必填。")
        text, refs, source = answer_from_facts(prompt, context, evidence)
        if source == "local-model" and refs and (short := conclusion(text)) and (
                question or recent_brief(short) and evidence[0] in refs):
            answer, cited, mode = short, refs, source
            if question and category in ("plan", "reminder", "activity"):
                # A short model answer may cite only one entry in a requested list.
                cited = evidence
        # No DB transaction remains open during inference. Recheck access before returning.
        latest = current(request, home)
        require(scope(latest) == scope(v), "可见范围已变化，请重新提问", 409)
        if any(latest["keeper"].get(k)!=v["keeper"].get(k) for k in ("guard","alerts","reminders","watch")):
            return respond(request,home,question,focus,use_model=False)
    items = [rows[e["id"]] for e in cited if e["id"] in rows]
    alerted = {a["id"] for a in v["keeper"]["alerts"]} if not question else set()
    ids = dict.fromkeys(item["device"] for item in items if item["device"] and item["device"] not in alerted)
    return dict(answer=answer, rows=items if question else [], evidence=[e["text"] for e in cited],
                mode=mode, stamp=v["clock"]["stamp"], devices=[dict(id=did) for did in ids])


@router.get("/summary")
def summary(request: Request, home: str):
    return respond(request, home)


@router.post("/ask")
def ask(request: Request, home: str, data: Question):
    profile = keeper_models.get_profile(request, home)
    marker = keeper_models.active.set(profile)
    try:
        reply = _ask(request, home, data)
        if profile and (reply.get("intent") or reply.get("mode") == "local-model"):
            reply["provider"] = profile.provider
        return reply
    finally:
        keeper_models.active.reset(marker)


def _ask(request, home, data):
    if data.suggestion:
        require(not data.focus and not data.sleepChoice,"请单独选择一项建议。",409)
        return keeper_dialogue.choose(current(request,home),data.question,data.suggestion)
    if data.sleepChoice:
        require(not data.focus,"请重新选择睡前方案。",409)
        v = current(request,home)
        preview = keeper_planner.propose(v,data.question,"",None,data.sleepChoice)
        require(preview and preview.get("ticket"),"睡前方案已变化，请重新提问。",409)
        return preview
    q=keeper_commands.compact(data.question)
    if keeper_context.DELAY.search(q) and not keeper_commands.GAS.search(q):
        return keeper_context.schedule(current(request,home),q,data.focus)
    if not data.focus and keeper_context.WEATHER_STATEMENT.fullmatch(q):
        if result:=keeper_context.weather(current(request,home),q):
            return result
    if not data.focus and (match:=keeper_scenes.EXCLUSION.fullmatch(q)):
        return keeper_scenes.except_devices(current(request,home),match)
    explicit_scene=re.match(r"^(?:请|帮我|现在)*(?:运行|执行|启动|进入)",q)
    ac_request="空调" in q and re.search(r"调到|设为|开到|风速|调成|设置为",q)
    if keeper_queries.OCCUPANCY.fullmatch(q) or keeper_queries.REASON.search(q) or ac_request or explicit_scene:
        v=current(request,home)
        if data.focus:
            require(any(d["id"]==data.focus for d in v["devices"]),"追问的设备不可用，请重新选择",409)
        if result:=keeper_queries.explain(v,q,data.focus):
            return result
        if (ac_request or explicit_scene) and not keeper_commands.inspection(q):
            preview=keeper_commands.preview(v,data.question,data.focus)
            if preview and (preview.get("ticket") or preview.get("choices")):
                return preview
    # Inference runs outside SQLite. Resolve against a fresh authorized snapshot
    # afterwards, including when the local model is slow or unavailable.
    intent = None
    prior_scope = None
    if keeper_models.active.get() or os.getenv("QI_LOCAL_AI")=="1":
        v = current(request,home)
        if data.focus:
            require(any(d["id"]==data.focus for d in v["devices"]),"追问的设备不可用，请重新选择",409)
        prior_scope = scope(v)
        # Prior conversation can inform a reply, never supply a control target.
        intent = keeper_intent.classify(v,data.question,data.focus)
        if intent and intent.intent=="交流":
            if keeper_dialogue.should_converse(data.question,data.focus):
                dialogue=keeper_dialogue.converse(v,data.question,data.history,intent)
                latest=current(request,home)
                require(scope(latest)==prior_scope,"可见范围已变化，请重新提问",409)
                if dialogue:
                    return keeper_dialogue.render(latest,data.question,dialogue)
                return keeper_context.response(latest,"我没能可靠地理解这句话。能再说说你现在最在意的是什么吗？")
            intent=None
    reply = respond(request,home,data.question,data.focus,use_model=False,intent=intent,prior_scope=prior_scope)
    if intent:
        reply["intent"] = intent.intent
    return reply


class SceneChoice(Input):
    menu: str = Field(pattern="^[a-f0-9]{32}$")
    key: str = Field(min_length=1,max_length=80)


@router.post("/scene-choice")
def scene_choice(request:Request,home:str,data:SceneChoice):
    return keeper_scenes.choose(current(request,home),data.menu,data.key)


class Decision(Input):
    ticket: str = Field(min_length=32,max_length=32)
    confirm: StrictBool
    selected: list[str] | None = None


@router.post("/decision")
def decide(request: Request, home: str, data: Decision):
    return keeper_commands.decide(request,home,data.ticket,data.confirm,data.selected)


class Advice(Input):
    key: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("/advice")
def advice(request: Request, home: str, data: Advice):
    v = current(request,home)
    tip=next((t for t in v["keeper"]["advice"] if t["key"]==data.key),None)
    if tip and tip.get("goal"):
        d=next(d for d in v["devices"] if d["id"]==tip["device"])
        need=Need((tip["goal"],),(d["room"],))
        room=next(r["name"] for r in v["rooms"] if r["id"]==d["room"])
        if menu:=keeper_planner.scene_options(v,need,room,origin=data.key):
            return menu
        if d["kind"]=="airConditioner" and sum(x["kind"]==d["kind"] and x["room"]==d["room"] for x in v["devices"])==1:
            return keeper_planner.plan_need(v,need,origin=data.key)
    return keeper_commands.confirmable(v,"","",keeper_commands.advice_plan(v,data.key))
