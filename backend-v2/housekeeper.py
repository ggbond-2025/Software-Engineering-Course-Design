"""V2 household answers and confirmation of explicitly requested actions."""
import os
import re
from datetime import datetime
from fastapi import APIRouter, Request
from pydantic import Field, StrictBool
import keeper_commands
import keeper_intent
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
    focus: str = Field(default="", max_length=64)


def current(request, home):
    with transaction(False) as db:
        view = snapshot(db, request)
    require(view["houseId"] == home, "家庭已切换，请刷新", 409)
    return view


def scope(v):
    return (v["uid"], v["role"], [(d["id"], d["level"]) for d in v["devices"]],
            [r["id"] for r in v["rules"] if r["rule"]])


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
    if targets is None:
        targets = matching(devices, rooms, question)
    if focus:
        targets = [d for d in targets if d["id"] == focus]
    if category == "device" and "灯" in question:
        targets = [d for d in targets if d["kind"] in LIGHTS]
    for d in targets:
        room = rooms.get(d["room"], "未分配")
        issue = uncertain(d)
        readings = describe(d["values"]) or "暂无读数"
        detail = issue or "在线，" + readings
        add("device", f'{room} · {d["name"]}，{detail}',
            line(d["name"], room if issue else room+" · "+readings, issue or "在线",
                 device=d["id"], attention=bool(issue)))
    desk = v["keeper"]
    visible = {d["id"]:d for d in devices}
    for item in desk["plans"]:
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
            if (focus or len(targets) != len(devices)) and not any(d["id"] == row["device"] for d in targets):
                continue
            if not failed or row["result"] not in ("成功","处理中"):
                events.append((row["stamp"], row["name"], row["action"], row["result"],
                               row["device"] if row["device"] in visible else None))
    recent = sorted((e for e in events if start <= e[0] <= now+1), key=lambda e:e[0], reverse=True)
    for stamp, name, action, result, did in recent[:10]:
        add("activity", f"{when(stamp)} · {name} · {action} · {result}",
            line(name, when(stamp)+" · "+action, result, device=did, attention=result not in ("成功","完成")))

    selected = [e for e in evidence if e["type"] == category]
    if not question:
        selected = sorted(evidence, key=lambda e: ["reminder","plan","activity","device"].index(e["type"]))
    selected = selected[:18]
    context = dict(家庭时间=when(now), 统计范围="当前账号可见设备，动态自"+when(start)+"起最近10条",
                   离家巡检=desk.get("guard",{}).get("phase","未开启"), **metrics)
    return context, selected, rows


def device_answer(device, question):
    name = device["name"]
    if reason := uncertain(device):
        return f"{name}：{reason}，当前状态待核实。"
    values = device["values"]
    keys = {"亮度":"brightness", "色温":"kelvin", "湿度":"humidity", "温度":"air", "音量":"volume"}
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
    normalized = intent.text if intent else ""
    if question and (personal:=keeper_commands.personal(v,question,focus,intent.intent if intent else "")):
        return personal
    checking = keeper_commands.inspection(question)
    if question and (not intent or intent.intent in ("控制","场景")) and not checking:
        preview = keeper_commands.preview(v,question,focus,normalized)
        if preview:
            return preview
        if intent:
            return dict(answer="还不能确定要执行的动作，请说出设备名称和目标状态。",stamp=v["clock"]["stamp"],
                        mode="fallback",devices=[],rows=[],evidence=[])
    if intent and intent.intent=="澄清" and not checking:
        return dict(answer="请再说明一下想查看的状态或要执行的操作。",stamp=v["clock"]["stamp"],
                    mode="fallback",devices=[],rows=[],evidence=[])
    if category=="device" and question:
        question = question.replace("多亮","亮度").replace("多响","音量")
        if intent and intent.intent=="出门检查":
            return direct(v,"出门前检查",rooms)
        result = keeper_queries.power_answer(v,question,rooms,focus,intent)
        if result:
            return result
    if category == "device" and question and not focus:
        result = direct(v, question, rooms)
        if result:
            return result
    context, evidence, rows = facts(v, question, rooms, category, focus,normalized)
    summary = f'可见 {context["可见设备"]} 台设备，{context["在线设备"]} 台在线，{context["亮灯数"]} 盏灯亮着。'
    if context["灯具待核实"]:
        summary += f'另有 {context["灯具待核实"]} 盏灯待核实。'
    mode = "fallback"
    cited = evidence
    guard = v["keeper"].get("guard")
    show_guard = guard and (category=="reminder" or history or
                            (not question and (guard["phase"]!="未开启" or "recoveredAt" in guard)))
    if not question:
        answer = summary
        cited = [e for e in evidence if e["type"] != "device"][:5] or evidence[:5]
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
            # The model does not need an inventory to restate verified totals.
            totals = dict(id="0", type="summary", text=summary)
            evidence = [totals] + [e for e in evidence if e["type"] != "device"][:4]
            context = {"家庭时间":context["家庭时间"], "离家巡检":context["离家巡检"]}
            prompt = "简报限40字，先报异常，否则用一句话概括家庭近况。不写标题、分项或引用编号，evidenceIds必填。"
        text, refs, source = answer_from_facts(prompt, context, evidence)
        if source == "local-model" and refs and (short := conclusion(text)) and (question or not re.search("守护|巡检",short)):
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
    ids = dict.fromkeys(item["device"] for item in items if item["device"])
    return dict(answer=answer, rows=items if question else [], evidence=[e["text"] for e in cited],
                mode=mode, stamp=v["clock"]["stamp"], devices=[dict(id=did) for did in ids])


@router.get("/summary")
def summary(request: Request, home: str):
    return respond(request, home)


@router.post("/ask")
def ask(request: Request, home: str, data: Question):
    # Inference runs outside SQLite. Resolve against a fresh authorized snapshot
    # afterwards, including when the local model is slow or unavailable.
    intent = None
    prior_scope = None
    if os.getenv("QI_LOCAL_AI")=="1":
        v = current(request,home)
        if data.focus:
            require(any(d["id"]==data.focus for d in v["devices"]),"追问的设备不可用，请重新选择",409)
        prior_scope = scope(v)
        intent = keeper_intent.classify(v,data.question,data.focus)
    reply = respond(request,home,data.question,data.focus,use_model=False,intent=intent,prior_scope=prior_scope)
    if intent:
        reply["intent"] = intent.intent
    return reply


class Decision(Input):
    ticket: str = Field(min_length=32,max_length=32)
    confirm: StrictBool


@router.post("/decision")
def decide(request: Request, home: str, data: Decision):
    return keeper_commands.decide(request,home,data.ticket,data.confirm)


class Advice(Input):
    key: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("/advice")
def advice(request: Request, home: str, data: Advice):
    v = current(request,home)
    return keeper_commands.confirmable(v,"","",keeper_commands.advice_plan(v,data.key))
