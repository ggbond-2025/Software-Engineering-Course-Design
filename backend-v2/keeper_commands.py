"""Resolve explicit Chinese instructions against the caller's visible household."""
import re
import unicodedata
from dataclasses import dataclass
from threading import Lock
from time import monotonic

import keeper_adjustments as adjustments
from accounts import access
from automation import run_manual
from base import require
from catalog import CAPS, LIGHTS, TYPES, describe, valid
from db import ident, transaction
from devices import Control, submit
from homes import snapshot
from rooms import KINDS
from rules import Rule


class Clarify(Exception):
    def __init__(self, message, choices=(), together=""):
        super().__init__(message)
        self.choices = choices
        self.together = together


class Unrecognized(Clarify):
    """Only unresolved wording may be retried with a model paraphrase."""


@dataclass
class Plan:
    targets: list
    scene: dict | None = None
    mode: str | None = None
    skipped: int = 0
    advice: str = ""
    preset: bool = False


ALIASES = {
    "lamp": ("主灯","吸顶灯","顶灯"), "floorLamp": ("落地灯",), "night": ("小夜灯","夜灯"),
    "readingLamp": ("阅读灯","台灯"), "airConditioner": ("空调",), "tv": ("电视机",),
    "curtain": ("窗帘","窗纱","纱帘"), "speaker": ("音响","音箱"),
    "purifier": ("净化器",), "robotVacuum": ("扫地机","扫地机器人"),
    "exhaustFan": ("排风扇","排气扇","换气扇","抽风机","抽风扇","排风机","换气风扇"),
}
ROOM_ALIASES = {"厕所":"卫生间","洗手间":"卫生间","浴室":"卫生间","卫浴间":"卫生间",
                "盥洗室":"卫生间","大厅":"客厅","起居室":"客厅","卧房":"卧室"}
ON = ("打开","开启","开一下","开","启动","拉开","开始")
OFF = ("关闭","关掉","关上","关一下","关","停止","拉上","合上")
SWITCH = "|".join(ON+OFF)
ADJUST = r"(?:调节到|调整到|调成|调到|调至|设为|设成|设置为|设置到|设置|调为|改为|切换到|切换为)"
NUMBER = r"(\d{1,4})(%|度|℃|°C|K|档|厘米|cm)?"
FIELDS = {"亮度":"brightness","色温":"kelvin","温度":"target","目标温度":"target",
          "音量":"volume","开度":"curtain","风速":"fan","吸力":"suction","高度":"deskHeight"}


def compact(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).strip("，,。!！")


def room_scope(v, text, *, prefix=False):
    names = {compact(r["name"]):r["id"] for r in v["rooms"]}
    words = set(names) | (set(KINDS)-{"其他"}) | set(ROOM_ALIASES)
    found = [word for word in words if (text.startswith(word) if prefix else word in text)]
    found = {word for word in found if not any(word in longer and word!=longer for longer in found)}
    if not found:
        return None, ""
    ids = set()
    for word in found:
        canonical = ROOM_ALIASES.get(word,word)
        if word in names:
            ids.add(names[word])
        elif canonical in names:
            ids.add(names[canonical])
        else:
            ids.update(r["id"] for r in v["rooms"] if r.get("kind")==canonical)
    return ids, max(found,key=len)


def aliases(kind):
    return (TYPES[kind]["name"].removeprefix("智能"), *ALIASES.get(kind,()))


def inspection(text):
    """A request to check a fact must stay read-only, even when phrased politely."""
    if re.search(r"[吗么?？]\s*$",text) and not re.search(
            r"帮我|麻烦|请|给我|可以把|能把|能不能|可不可以|好吗|行吗|可以吗|"
            r"(?:能|可以).*(?:一点|一丢丢|些|点儿?)吗",text):
        return True
    return bool(re.search(
        r"看一下|看下|看看|查看|查询|查查|查一下|查下|确认一下|确认下|检查|了解一下|想知道|告诉我|"
        r"是不是|是否|有没有|有没|哪些|哪几|几台|多少|多亮|多响|几度|状态|[开关]没[开关]|[开关]了没|"
        r"(?:开启|打开|关闭|运行|开|关|转|亮)(?:着|的|没|了吗|了没|了嘛)|[开关]的吗|[开关]没开",text))


def restricted(text):
    return bool(re.search(r"别|不[要用许想必]|取消|如果|假如|等到|等会|一会儿|每天|明天|定时|今晚|稍后|分钟后|小时后|秒后|\d+点",text))


def spoken_number(match):
    percent, number, unit = match.groups()
    return str(adjustments.number(number)) + ("%" if percent else "") + (unit or "")


def resolve(v, text, focus, group, change=None, instruction=""):
    name = text.strip("的")
    pool = v["devices"]
    if name in ("它","这盏灯","这台","这个","这台设备","它们") or (not name and (focus or not change)):
        if not focus:
            raise Clarify("请告诉我要操作的设备名称，比如「关闭客厅主灯」。")
        return [d for d in pool if d["id"]==focus]
    room_ids,room_name = room_scope(v,name,prefix=True)
    if room_ids is not None:
        pool = [d for d in pool if d["room"] in room_ids]
        short = name[len(room_name):].lstrip("里的")
    else:
        short = name
    lights = short in ("灯","灯光","灯具","电灯","照明灯","照明","光线")
    def matches(d):
        if not short and change and change.field:
            return change.field in d["keys"]
        if lights:
            return d["kind"] in LIGHTS
        return short in aliases(d["kind"]) or compact(d["name"]) in (name,short)
    # Older presets store several different lamps under the same hardware kind.
    # Prefer the actual user-facing name over aliases such as "主灯".
    exact = [d for d in pool if compact(d["name"]) in (name,short)
             or (room_name and compact(d["name"])==room_name+short)]
    found = exact if exact and not (group or lights) else [d for d in pool if matches(d)]
    # A device name may contain a room name without having a room assignment.
    if not found and not group and not room_ids:
        found = [d for d in v["devices"] if compact(d["name"])==name]
    if focus:
        found = [d for d in found if d["id"]==focus]
    if len(found)>1 and not group:
        if change and all(d["kind"] in LIGHTS for d in found) and change.field in ("brightness",""):
            verb = "调亮" if change.direction>0 else "调暗"
            raise Clarify(f"想把{room_name}哪盏灯{verb}？可以说灯名，也可以说「都调」。",found,"全部"+instruction)
        raise Clarify("找到多个匹配的设备，请选一个，或明确说出要一起控制的范围。",found)
    if not found:
        raise Unrecognized("没有找到匹配的可见设备，请核对房间和设备名称。")
    return found


def parse_device(text):
    """Match the whole instruction. Never drop an unrecognized trailing clause."""
    power = None
    relative = adjustments.parse(text)
    if relative and not relative[0].startswith(("打开","开启","关闭","关掉")):
        return relative[0],None,"relative",relative[1],None
    text = re.sub(r"(打开|开启|关闭|关掉|启动|拉开|拉上)一下",r"\1",text)
    text = re.sub(r"(?<=[到至为成])一半$","50%",text)
    text = re.sub(r"(?<=[到至为成])(百分之)?(一百|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二三四五六七八九]|\d+)(度|档|%)?$",
                  spoken_number,text)
    if re.search(r"开[到至](?=\d)",text):
        power = True
        text = re.sub(r"开[到至](?=\d)", "调到", text)
    prefix = re.match(rf"({SWITCH})(.+)",text)
    if prefix:
        verb,text = prefix.groups()
        power = verb in ON
    else:
        suffix = re.fullmatch(rf"(.+?)({SWITCH})",text)
        if suffix:
            text,verb = suffix.groups()
            power = verb in ON
    field = None
    amount = None
    unit = None
    relative = adjustments.parse(text) if power is not None else None
    setting = re.fullmatch(rf"(.*?)(?:并|再|,)?{ADJUST}(?:到)?{NUMBER}",text,re.I)
    ac = re.fullmatch(rf"(.*?)(?:模式)?{ADJUST}(制冷|制热|除湿)(?:模式)?",text)
    if relative:
        text,amount = relative
        field = "relative"
    elif setting:
        text,value,unit = setting.groups()
        amount = int(value)
        for word in sorted(FIELDS,key=len,reverse=True):
            if text.endswith(word):
                text,field = text[:-len(word)],FIELDS[word]
                break
    elif ac:
        text,amount = ac.groups()
        field = "acMode"
    elif power is None:
        return None
    return text,power,field,amount,unit


def values_for(d, parsed):
    name,power,field,amount,unit = parsed
    keys = d["keys"]
    shade = "sheer" if "窗纱" in name or "纱帘" in name else "curtain"
    output = {}
    if power is not None:
        if "curtain" in keys:
            output[shade] = 100 if power else 0
        elif "cleaning" in keys:
            output["cleaning"] = power
        else:
            output["power"] = power
    if amount is not None:
        if field=="relative":
            try:
                field,amount = adjustments.values(d,name,amount)
            except ValueError as exc:
                raise Clarify(str(exc)) from exc
            if field=="brightness" and power is None and not d["values"]["power"] and amount>d["values"][field]:
                output["power"] = True
        if field is None:
            field = next((k for k in ("brightness","target",shade,"volume","deskHeight") if k in keys),None)
        if unit and unit.upper()=="K" and field=="brightness":
            field = "kelvin"
        if field=="curtain":
            field = shade
        if unit=="厘米":
            unit = "cm"
        if field not in keys or unit and unit.upper().replace("度","°C") != compact(CAPS[field]["unit"]).upper():
            raise Clarify("设备不支持这个参数或单位，请核对后重试。")
        output[field] = amount
    for k,value in output.items():
        if k not in keys or CAPS[k]["mode"]!="write":
            raise Clarify("这台设备不支持该对话操作，请在设备详情中查看可用控制。")
        if not valid(k,value):
            cap = CAPS[k]
            raise Clarify(f'{cap["name"]}请设在 {cap["min"]} 到 {cap["max"]}{cap["unit"]} 之间。')
    return output


def target(v,d,values):
    if d["level"]!=2:
        raise Clarify("当前账号只有查看权限，不能控制这台设备。")
    if d["issue"] or (d["last"] or {}).get("result")=="处理中":
        raise Clarify(d["name"]+" · "+(d["issue"] or "上一条指令正在处理")+"，请稍后重试。")
    room = next((r["name"] for r in v["rooms"] if r["id"]==d["room"]),
                "全屋" if d["room"]=="whole" else "未分配")
    return dict(id=d["id"], name=d["name"], room=room, values=values,
                before={k:d["values"][k] for k in values if k in d["values"]}, last=d["last"])


def plan(v, question, focus):
    q = compact(question)
    if inspection(q):
        return None
    q = re.sub(r"(?:好不好|好嘛|好吗|行吗|可以吗|行不行|行不)\??$","",q)
    if re.search(r"(?:能不能|可不可以|能|可以).*(?:一点|一丢丢|些|点儿?)吗\??$",q):
        q = re.sub(r"能不能|可不可以|(?<!智)能|可以","",q,count=1)
        q = re.sub(r"吗\??$","",q)
    if re.match(r"^(?:能|可以|能不能|可不可以)?(?:请|帮我|麻烦|给我|把)|^(?:能不能|可不可以)",q):
        q = re.sub(r"^(?:能不能|可不可以|能|可以)","",q)
        q = re.sub(r"吗\??$","",q)
    if not q or re.search(r"[?？]|吗|么|哪些|多少|是否|怎么|如何|为什么|了吗|有没有|能否|开着|关着|过没|谁|记录|刚才|提醒|检查",q):
        return None
    q = re.sub(r"^(?:那就|那|请|麻烦你|麻烦|你帮我|帮我|帮忙|给我|现在|把|将|让|我想要|我想|能不能|可以|,)+","",q)
    q = re.sub(r"(?:一下|吧|呗|啦|啊|呀|哦|哈|嘛|谢谢|,)+$","",q)
    if focus and q in ON+OFF:
        q += "它"
    if restricted(q):
        if re.search(r"别|不[要用许想必]|取消",q):
            raise Clarify("好的，保持现在的状态，没有执行操作。")
        if re.search(rf"{SWITCH}|{ADJUST}|执行|运行|调|升|降",q):
            raise Clarify("没有执行操作。对话支持立即控制，定时和条件请在「自动化」中设置。")
        return None
    scene = re.fullmatch(r"(?:运行|启动|执行|开启|打开|切换到|进入)(?:场景)?[「“]?(.+?)[」”]?(?:场景|模式)?",q)
    if scene:
        choices = [r for r in v["rules"] if r["rule"] and r["rule"]["kind"]=="manual"
                   and compact(r["name"])==scene[1]]
        if len(choices)>1:
            raise Clarify("有多个同名场景，请在「自动化」中选择。")
        if choices:
            item = choices[0]
            if not item["enabled"]:
                raise Clarify("这个场景已暂停，请先在「自动化」中启用。")
            devices = {d["id"]:d for d in v["devices"]}
            rule = item["rule"]
            targets = [target(v,devices[a["device"]],a["values"]) for a in rule["actions"]]
            return Plan(targets,item,v["home"]["mode"] if rule["mode"] else None)
        if q.startswith(("执行","运行","进入")) or q.endswith("场景"):
            raise Clarify("没有找到可运行的同名手动场景，请检查名称或权限。")
    # A compound instruction is previewed only if every clause resolves cleanly.
    clauses = re.split(rf"(?:,?(?:然后|同时|并且|并|再)|,|和|、)(?=(?:{SWITCH}|把|将)(?!大|小|一点|点|些))",q)
    shared = re.fullmatch(rf"({SWITCH})([^,]+(?:和|、)[^,]+)",q)
    if shared and len(clauses)==1:
        clauses = [shared[1]+name for name in re.split("和|、",shared[2])]
    if len(clauses)>1:
        targets = []
        skipped = 0
        for clause in clauses:
            try:
                part = plan(v,clause,"")
            except Clarify as exc:
                raise Clarify(f"「{clause}」需要核对。{exc} 请分开发送。") from exc
            if not part or part.scene:
                raise Clarify("请分开发送不同类型的操作，本次没有执行。")
            targets.extend(part.targets)
            skipped += part.skipped
        if len({t["id"] for t in targets})!=len(targets):
            raise Clarify("同一设备出现多次，请分开发送，避免指令冲突。")
        return Plan(targets,skipped=skipped)
    group = bool(re.search(r"全部|所有|全屋|全家|都",q))
    q = re.sub(r"全部|所有|全屋|全家|都","",q)
    parsed = parse_device(q)
    if not parsed:
        if re.search(rf"{ADJUST}|开到|关掉|打开|关闭|开启|执行|运行",q):
            raise Unrecognized("没有识别到完整操作，请写明要控制的设备和动作。")
        return None
    found = resolve(v,parsed[0],focus,group,parsed[3] if parsed[2]=="relative" else None,q)
    if not found:
        raise Clarify("请重新选择设备。")
    targets = [target(v,d,values_for(d,parsed)) for d in found if not group or d["level"]==2]
    if not targets:
        raise Clarify("当前账号没有可控制的匹配设备。")
    return Plan(targets,skipped=len(found)-len(targets))


# Only a short-lived, single-use reference crosses the confirmation boundary.
_pending = {}
_lock = Lock()


def advice_plan(v,key):
    tip = next((a for a in v["keeper"]["advice"] if a["key"]==key),None)
    require(tip and tip["values"],"当前环境或建议已变化，请重新查看。",409)
    device = next(d for d in v["devices"] if d["id"]==tip["device"])
    return Plan([target(v,device,tip["values"])],advice=key)


def preset_devices(v,question,focus):
    from keeper_queries import select_devices
    saved = v["keeper"].get("presets",{})
    devices = select_devices(v,question)
    if devices is None:
        devices = v["devices"]
    fields = {value for word,value in FIELDS.items() if word in question}
    if "声音" in question:
        fields.add("volume")
    if "窗纱" in question or "纱帘" in question:
        fields.add("sheer")
    return [(d,{k:x for k,x in saved[d["id"]].items() if not fields or k in fields})
            for d in devices if d["id"] in saved and (not focus or d["id"]==focus)
            and fields.issubset(saved[d["id"]])]


def preset_plan(v,question,focus):
    matches = preset_devices(v,question,focus)
    if not matches:
        raise Clarify("还没有匹配的个人偏好。可以在「习惯与偏好」里添加。")
    if len(matches)>1:
        raise Clarify("想用哪台设备的偏好？请选一台。",[d for d,_ in matches])
    device,values = matches[0]
    return Plan([target(v,device,values)],preset=True)


def personal(v,question,focus,intent):
    if not re.search(r"偏好|喜欢的|平时|习惯|惯用|常用|往常|老样子|照旧",question) and intent!="偏好":
        return None
    reply = dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    if restricted(question) or re.search(r"记住|保存(?!的|了)|忘掉|删除|修改偏好|清除",question):
        return dict(reply,answer="没有更改设备或偏好。个人偏好可在「习惯与偏好」里管理。")
    if inspection(question) or re.search(r"什么|多高|几档|怎样|如何|怎么|哪种|为什么|偏好呢",question) or not re.search(
            r"用|按|照|调|恢复|设为|换成|改成|老样子|来一",re.sub("空调|常用|惯用","",question)):
        for d,values in preset_devices(v,question,focus):
            reply["rows"].append(dict(title=d["name"],detail="我的偏好",status=describe(values),
                                      device=d["id"],attention=False))
            reply["devices"].append(dict(id=d["id"]))
        return dict(reply,answer="你保存的个人偏好如下。" if reply["rows"] else "还没有匹配的偏好，可以在「习惯与偏好」里添加。")
    if re.search(r"\d|百分之|[一二两三四五六七八九十]+[度档]|然后|同时|并且|打开|关掉|关闭",question):
        return dict(reply,answer="请把套用偏好与其他操作分开发送，避免改错设备或数值。")
    try:
        action = preset_plan(v,question,focus)
    except Clarify as err:
        return dict(reply,answer=str(err),choices=[d["id"] for d in err.choices])
    return confirmable(v,question,focus,action)


def preview(v,question,focus,normalized=""):
    reply = dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    try:
        try:
            action = plan(v,question,focus)
        except Unrecognized:
            if not normalized:
                raise
            action = None
        if not action and normalized and not inspection(question) and not restricted(question):
            # Rewrites must preserve the requested scope. Never promote a single
            # device to a group, or infer a new setpoint from an imprecise request.
            rooms,_ = room_scope(v,question)
            rewritten_rooms,_ = room_scope(v,normalized)
            if rooms is not None and rewritten_rooms is not None and not rewritten_rooms.issubset(rooms):
                raise Clarify("请核对要控制的房间和设备。")
            if re.search(r"全部|所有|全屋|全家|都",normalized) and not re.search(r"全部|所有|全屋|全家|都",question):
                raise Clarify("请确认要控制哪台设备，或明确说明要一起控制的范围。")
            if re.findall(r"\d+",normalized)!=re.findall(r"\d+",compact(question)):
                raise Clarify("请再说一下要设置的数值和单位。")
            try:
                action = plan(v,normalized,focus)
            except Clarify as err:
                # An ambiguous rewrite must respect the same room and device
                # constraints as a resolved preview, including its group option.
                if err.choices and rooms is not None and any(d["room"] not in rooms for d in err.choices):
                    raise Clarify("请核对要控制的房间和设备。") from err
                if err.together and any(d["name"] in question for d in err.choices):
                    raise Clarify("请确认要调节的灯。",err.choices) from err
                raise
            if action and rooms is not None and any(
                    d["room"] not in rooms for d in v["devices"] if any(t["id"]==d["id"] for t in action.targets)):
                raise Clarify("指定房间内没有找到匹配的设备，请核对房间和设备名称。")
            if action and action.scene and not (action.scene["name"] in question or
                    (action.scene["name"]=="观影" and "电影" in question)):
                raise Clarify("要运行哪个手动场景？请说出场景名称。")
            if action and not action.scene:
                ids = {t["id"] for t in action.targets}
                named = {d["id"] for d in v["devices"] if d["name"] in question}
                kinds = {k for k in TYPES if any(word in question for word in aliases(k))}
                if ((named and not ids.issubset(named)) or
                        (not named and kinds and any(d["id"] in ids and d["kind"] not in kinds for d in v["devices"]))):
                    raise Clarify("设备名称有歧义，请指定房间和设备。")
            question = normalized
    except Clarify as err:
        if err.together:
            reply["together"] = err.together
        return dict(reply,answer=str(err),choices=[d["id"] for d in err.choices])
    if not action:
        return None
    return confirmable(v,question,focus,action)


def confirmable(v,question,focus,action):
    reply = dict(mode="fallback",stamp=v["clock"]["stamp"],evidence=[],rows=[],devices=[])
    key = ident()
    with _lock:
        while _pending and (len(_pending)>=256 or next(iter(_pending.values()))[0]<=monotonic()):
            del _pending[next(iter(_pending))]
        _pending[key] = (monotonic()+120,v["uid"],v["houseId"],question,focus,action)
    scene = action.scene
    title = f'将运行「{scene["name"]}」' if scene else f'将调整 {len(action.targets)} 台设备'
    if action.preset:
        title = "将套用你的个人偏好"
    reply.update(answer=f"{title}，请确认。",ticket=key)
    if action.skipped:
        reply["answer"]+=f"\n已排除 {action.skipped} 台只读设备。"
    for t in action.targets:
        reply["devices"].append(dict(id=t["id"]))
        reply["rows"].append(dict(title=t["name"],device=t["id"],attention=False,
            detail=t["room"]+(" · 当前"+describe(t["before"]) if t["before"] else ""),
            status=describe(t["values"])))
    if scene and scene["rule"]["mode"]:
        reply["rows"].append(dict(title="家庭模式",detail=action.mode,status=scene["rule"]["mode"],
                                  device=None,attention=False))
    if scene and scene["rule"]["conditions"]:
        reply["answer"]+="\n确认时会检查场景条件，条件不满足则跳过。"
    return reply


def decide(request,home,key,confirm):
    with transaction() as db:
        user = access(db,request,home)
        with _lock:
            entry = _pending.get(key)
            require(entry and entry[1:3]==(user["uid"],home),"预览不可用，请重新发送指令。",409)
            del _pending[key]
        if not confirm:
            return dict(cancelled=True)
        expires,_,_,question,focus,original = entry
        require(monotonic()<expires,"预览已过期，请重新发送指令。",409)
        v = snapshot(db,request)
        try:
            if original.advice:
                action = advice_plan(v,original.advice)
            elif original.preset:
                action = preset_plan(v,question,focus)
            else:
                action = plan(v,question,focus)
        except Clarify:
            action = None
        require(action==original,"设备、场景或权限已变化，请重新发送指令。",409)
        if action.scene:
            r = Rule.model_validate(action.scene["rule"])
            run = run_manual(db,user,home,action.scene["id"],r)
            return dict(run=run,events=[])
        events = []
        for t in action.targets:
            result = submit(db,user,home,t["id"],Control(requestId=ident(),values=t["values"]))
            events.append(result["id"])
        return dict(run=None,events=events)
