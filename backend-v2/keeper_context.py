"""Interpret observations without treating a guess as a device command."""

import re
from datetime import datetime
from catalog import describe
from environment import zone
from keeper_adjustments import number
from rules import Action, Rule

import keeper_commands as commands
from keeper_needs import inventory, usable, comfort, climate_target
from departure import uncertain


# The model may choose a possible effect, never the device or the follow-up text.
EFFECTS = {
    "升温": ("屋里可能会变冷", "好冷"),
    "降温": ("屋里可能会变热", "好热"),
    "除湿": ("屋里可能会变得潮湿", "湿气重"),
    "遮阳": ("阳光可能会晃眼", "阳光刺眼"),
    "柔光": ("灯光可能太刺眼", "灯光刺眼"),
    "调亮": ("光线可能不够用", "光线不足"),
    "安静": ("声音可能会打扰休息", "有点吵"),
    "净化": ("空气里的灰尘可能让人不舒服", "灰尘多"),
    "换气": ("屋里可能不够通风", "通通风"),
}
OUTSIDE = r"(?:外面|外头|室外|户外|屋外|窗外|外边|天气|气温)"
WEATHER = re.compile(
    OUTSIDE + r".{0,6}(?:冷|热|降温|升温|几度|多少度|温度|湿度|刮风|风大)|"
    r"天气|气温|下(?:起了?|着|大|小|暴)?[雨雪]|大雪|暴雪|寒潮|寒流|降雪|暴雨|暴晒|高温天|刮大风"
)
METRIC = re.compile(r"室温|气温|温湿度|温度|湿度|几度|多少度")
DEVICE = re.compile(r"空调|冰箱|目标|设定|设置|加湿器|传感器|温度计|温湿度计|调到|调成|调高|调低|设为|调至")


def response(v, answer, **extra):
    return dict(
        answer=answer, stamp=v["clock"]["stamp"], mode="fallback", devices=[], rows=[], evidence=[], **extra
    )


# Recognize relative times before inference so an unparsed delay can never
# be dropped when a model rewrites a command as an immediate action.
DELAY = re.compile(r"(?:分钟|小时|钟头|秒钟?|刻钟)(?:以|之)?后")
COUNTDOWN = re.compile(
    r"(?:请|麻烦你?|帮我|给我|在|过)*"
    r"(\d{1,6}|一百|[一二三四五六七八九]?十[一二三四五六七八九]?|[一两二三四五六七八九]|半)"
    r"(?:个)?(分钟|小时|钟头|秒钟?|刻钟)(?:以|之)?后,?(?:再)?(.+)"
)
WEATHER_STATEMENT = re.compile(
    r"(?:现在|今天)?(?:外面|外边|外头|室外|窗外|屋外)?(?:又|开始)?"
    r"(?:下(?:起了?|着|大|小|暴)?[雨雪]|降温|刮大风)(?:了|啦|呢)?"
)


def schedule(v, q, focus):
    """Return an editable, unsaved rule. Only the rules endpoint can arm it."""
    match=COUNTDOWN.fullmatch(q)
    if re.search(r"不[要用许想必]|别|取消|先不",q):
        return response(v,"没有新建倒计时，已保存的计划不会改变。")
    if not match or commands.inspection(q) or re.search(r"如果|每|假如|要是|[吗么?]|全部|所有|全屋|都",q):
        return response(v,"未安排操作。请写明一次倒计时和一台设备，例如「十分钟后关闭客厅主灯」。")
    if v["role"]=="member":
        return response(v,"只有家庭所有者和管理员可以保存倒计时，未执行操作。")
    amount,unit,command=match.groups()
    scale={"分钟":60,"小时":3600,"钟头":3600,"秒":1,"秒钟":1,"刻钟":900}[unit]
    seconds=scale//2 if amount=="半" else number(amount)*scale
    if not 1<=seconds<=604800:
        return response(v,"倒计时需要在 1 秒到 7 天之间，未安排操作。")
    if DELAY.search(command) or commands.restricted(command) or commands.adjustments.parse(command):
        return response(v,"请指定一个时间和明确的开关或设定值，未安排操作。")
    try:
        plan=commands.plan(v,command,focus)
    except commands.Clarify as err:
        return response(v,str(err)+" 尚未安排倒计时。",choices=[d["id"] for d in err.choices])
    if not plan or plan.scene or plan.skipped or len(plan.targets)!=1:
        return response(v,"请指定一台设备的开关或参数。多个动作可在「自动化」中设置。")
    t=plan.targets[0]
    change=describe(t["values"])
    label=t["name"]
    if any(d["id"]!=t["id"] and d["name"]==label for d in v["devices"]):
        label+=" · 编号 "+t["id"][-6:]
    rule=Rule(name=(label+" · "+change)[:48],kind="time",countdown=seconds,
              actions=[Action(device=t["id"],values=t["values"])])
    now=v["clock"]["stamp"]
    when=datetime.fromtimestamp(now+seconds,zone(v["home"]["zone"])).strftime("%m月%d日 %H:%M:%S")
    lines=[f'倒计时草稿 · {t["room"]} · {label} · {change}',
           f"保存后 {amount}{unit} 执行一次，不重复。现在保存预计在家庭时间 {when} 到期。"]
    if v["clock"].get("speed")==0:
        lines.append("家庭时钟已暂停，恢复走时后才会继续倒计时。")
    if v["keeper"].get("watch"):
        lines.append("离家巡检中，未获允许的计划到期会跳过。")
    existing=[r["id"] for r in v["rules"] if r["enabled"] and r["rule"] and r["rule"]["kind"]=="time"
              and (r.get("due") or 0)>max(now,r.get("water",0)) and any(
                  a["device"]==t["id"] and a["values"]==t["values"] for a in r["rule"]["actions"])]
    if existing:
        lines.append("这台设备已有相同动作的倒计时，请核对关联计划，避免重复保存。")
    lines.append("尚未保存。保存后可在「自动化」暂停或删除。")
    return response(v,"\n".join(lines),scheduleDraft=rule.model_dump(),relatedRules=existing)


def rooms_for(v, q):
    ids, _ = commands.room_scope(v, q)
    return {r["id"]: r["name"] for r in v["rooms"] if ids is None or r["id"] in ids}


def measurements(v, rooms, key):
    return {
        rid: value
        for rid in rooms
        if (value := v.get("environment", {}).get(rid, {}).get(key, {}).get("value")) is not None
    }


def indoor(v, q):
    if not METRIC.search(q) or DEVICE.search(q) or commands.restricted(q):
        return None
    if not (commands.inspection(q) or re.search(r"多高|多低|怎么样|(?:室温|气温|温湿度|温度|湿度)呢?\??$", q)):
        return None
    rooms = rooms_for(v, q)
    humidity = "湿度" in q
    fields = []
    if not humidity or re.search("室温|几度|多少度|温度|温湿度", q):
        fields.append((measurements(v, rooms, "air"), "℃"))
    if humidity:
        fields.append((measurements(v, rooms, "humidity"), "%"))
    lines = []
    for rid, name in rooms.items():
        values = [f"{data[rid]:g}{unit}" for data, unit in fields if rid in data]
        if values:
            lines.append(name + " " + "，".join(values))
    return response(v, "、".join(lines) + "。" if lines else "这个范围内暂时没有可靠的对应读数，请检查传感器。")


def climate_candidates(v, devices, goal, readings):
    candidates = set()
    for d in devices:
        rid = d["room"]
        if rid not in readings or d["kind"] != "airConditioner" or not usable(d):
            continue
        rule = comfort(v, d)
        if rule and rule["enabled"] and rule["status"].startswith(("调节中", "冲突暂停")):
            continue
        current = readings[rid]
        if goal == "除湿":
            if current >= 70:
                candidates.add(rid)
            continue
        cool = goal == "降温"
        target, _ = climate_target(v, d, cool, current)
        if target is not None and (current > target if cool else current < target):
            candidates.add(rid)
    return candidates


def observation(v, q, goal, reason, *, windows=False):
    rooms = rooms_for(v, q)
    lines, options = [reason], []
    if not rooms:
        return response(v, reason + "\n我没找到对应的房间。你指的是哪一间？")
    devices = [d for d in v["devices"] if d["room"] in rooms and not uncertain(d)]
    prefix = next(iter(rooms.values())) if len(rooms) == 1 else ""
    scoped = commands.room_scope(v, q)[0] is not None
    if scoped and len(rooms) > 1:
        return response(v, reason + "\n你想先检查哪个房间？")
    if windows and any(d["kind"] in ("contact", "smartDoor") for d in devices):
        options.append(dict(label="检查门窗", question=prefix + "门窗状态"))
    candidates = set()
    if goal in ("升温", "降温", "除湿"):
        humid = goal == "除湿"
        readings = measurements(v, rooms, "humidity" if humid else "air")
        label, unit = ("湿度", "%") if humid else ("室温", "℃")
        if readings:
            pick = max if humid or goal == "降温" else min
            rid = pick(readings, key=readings.get)
            lines.append(f"{rooms[rid]}当前{label} {readings[rid]:g}{unit}。")
            if len(readings) > 1:
                options.append(dict(label="查看各房间" + label, question="查看室内" + label))
        elif not humid:
            lines.append("还没有可靠的室温读数，建议先确认屋里是否需要调温。")
        candidates = climate_candidates(v, devices, goal, readings)
        if goal == "升温":
            cooling = [
                d
                for d in devices
                if d["kind"] == "airConditioner"
                and usable(d)
                and d["values"].get("power")
                and d["values"].get("acMode") == "制冷"
            ]
            if len(cooling) == 1:
                ac = cooling[0]
                rule = comfort(v, ac)
                room = rooms[ac["room"]]
                if rule and rule["enabled"]:
                    lines.append(f"{room}空调关联了舒适温控，建议先检查温区设置。")
                    candidates.discard(ac["room"])
                else:
                    lines.append(f"{room}空调正在制冷。要不要先关掉它，避免继续降温？")
                    options.insert(0, dict(label=f"预览关闭{room}空调", question="关闭它", focus=ac["id"]))
    elif goal:
        capabilities = inventory(v)
        candidates = {rid for rid in rooms if goal in capabilities[rid]}
        if goal == "安静":
            candidates &= {
                d["room"]
                for d in devices
                if d["kind"] in ("tv", "speaker")
                and usable(d)
                and d["values"].get("power")
                and d["values"].get("volume", 0) > 0
            }
            if not candidates:
                lines.append("目前没发现正在播放声音的可控电视或音箱。")
    if candidates and not any("focus" in option for option in options):
        place = rooms[next(iter(candidates))] if len(candidates) == 1 else ""
        lines.append(f"要不要看看{place}的{goal}方案？" if place else f"需要选个房间{goal}吗？")
        options.insert(0, dict(label="查看" + place + goal + "方案", question=place + EFFECTS[goal][1]))
    elif goal == "升温" and options and options[0]["label"] == "检查门窗":
        lines.append("可以先检查门窗有没有关好，减少冷风吹进来。")
    if not options:
        lines.append("你现在感觉如何，想调整什么？" if goal else "建议先手动检查门窗是否关好。")
    return response(v, "\n".join(lines), followUps=options)


def after_weather(q):
    # Strip only a standalone observation. Keep conditions, negations, times
    # and room constraints intact for the command parser.
    match = re.fullmatch(WEATHER_STATEMENT.pattern+r"[,。]+(.+)",q)
    if match and re.search(
        r"打开|关闭|关掉|开启|启动|运行|调到|调低|调高|调成|开灯|关灯|检查|查看|"
        r"开窗|关窗|空调|门窗|窗户|室温|屋里|室内|觉得|好冷|好热|有点冷|有点热",
        match[1],
    ):
        return match[1]
    return q


def uncertain_observation(q):
    return re.search(r"好像|可能|似乎|也许|说不定|快要|快下|仿佛|担心|害怕|有点怕|不安|期待|喜欢|开心|紧张",q)


def weather(v, q):
    if not WEATHER.search(q) or commands.GAS.search(q):
        return None
    if "气温" in q and (commands.room_scope(v, q)[0] is not None or re.search("室内|屋里|家里", q)):
        return None
    if re.search(r"别|不要|不用|先不|不想|取消", q):
        return response(v, "明白，我会保持设备现状。")
    if re.search(r"如果|假如|要是|明天|后天|今晚|明早|一会|预报|会不会|会下|将要|下周|昨天|未来|待会", q):
        return response(
            v,
            "我只能查看模拟网关当前的天气，无法核实过去或预报未来的天气。\n"
            "如果担心天气变化，可以先看看室温。",
            followUps=[dict(label="查看室温", question="查看室温")],
        )
    if re.search(
        r"打开|关闭|关掉|开启|启动|运行|调到|调高|调低|调成|设置|开灯|关灯|开窗|关窗|"
        r"门窗|窗户|空调|窗帘|守护|出门|检查|计划|提醒|记录|室温|室内|屋里|我好冷|我很冷",
        q,
    ):
        return None
    if re.search(r"不冷|不热|不下[雨雪]|没(?:有)?下[雨雪]", q) and not commands.inspection(q):
        return response(v, "听起来你觉得外面的情况变了。屋里现在还需要调整吗？")
    if uncertain_observation(q) and not commands.inspection(q):
        return response(v,"我没法确认接下来的天气。你想聊聊现在的感受，还是想检查一下家里的情况？")
    if not re.search("怎么办|怎么做|怎么处理|建议|要注意", q) and re.search(
        r"天气(?:如何|怎样|怎么样|咋样)|气温|温度|湿度|几度|多少度|吗|是否|没下|没有下|有没有|[?？]|"
        r"下[雨雪]了没|^(?:今天|现在|当前)?(?:的)?天气$",
        q,
    ):
        clock = v["clock"]
        data = [clock["weather"]] if clock.get("weather") else []
        if clock.get("outdoor") is not None:
            data.append(f'室外 {clock["outdoor"]:g}℃')
        if clock.get("outdoorHumidity") is not None:
            data.append(f'相对湿度 {clock["outdoorHumidity"]:g}%')
        return response(
            v,
            "模拟网关当前设定为" + "，".join(data) + "。我没有接入实时天气。"
            if data
            else "我没有接入实时天气，模拟网关也暂时没有提供天气数据。",
        )
    if re.search("雪|降温|冷|寒", q):
        return observation(
            v,
            q,
            "升温",
            "听你说" + ("外面下雪了" if "雪" in q else "外面降温了") + "，屋里可能会逐渐变冷。",
            windows=True,
        )
    if "雨" in q:
        return observation(v, q, "除湿", "下雨时开着窗可能会飘雨进来，屋里也容易受潮。", windows=True)
    if "风" in q:
        return observation(v, q, None, "外面风大，开着的门窗可能会被吹动。", windows=True)
    if re.search("热|升温|高温|暴晒", q):
        return observation(v, q, "降温", "外面热，屋里也可能会逐渐升温。")
    return response(v, "你提到了天气，是想了解模拟天气，还是担心室内环境受到影响？")


def vague(q):
    return re.search(r"不舒服|不太对劲|怪怪的|不对劲|不太好|有点奇怪|哪里不对", q) and not re.search(
        r"光|亮|暗|温|湿|闷|热|冷|噪|声音|吵|味|空气|风", q
    )


def clarify(v, q, intent):
    if vague(q):
        return response(
            v, "听起来你有点不适，我还不确定跟室内环境有没有关系。\n" "你觉得偏冷、偏热、闷，还是有别的原因？"
        )
    if intent and intent.intent == "推测" and intent.text in EFFECTS and not commands.restricted(q):
        return observation(v, q, intent.text, "我猜你是担心" + EFFECTS[intent.text][0] + "。")
    if re.fullmatch(r"[这那它](?:个|台)?是(?:什么|啥)(?:呀|啊|呢)?\??", q):
        return response(v, "你是想了解某台设备或某个功能吗？告诉我名字，我可以帮你看看。")
    _, room = commands.room_scope(v, q)
    if room:
        return response(v, f"你提到了{room}，我还不确定哪里需要改善。是温度、光线，还是别的情况？")
    excerpt = q[:35] + ("…" if len(q) > 35 else "")
    return response(v, f"你提到「{excerpt}」，我还没听明白你想了解什么。能再说说家里发生了什么吗？")
