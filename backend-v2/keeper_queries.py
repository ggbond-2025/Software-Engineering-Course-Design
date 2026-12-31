"""Resolve state questions using visible entities and the latest confirmed readings."""
import re
from datetime import datetime
from environment import zone

from catalog import LIGHTS, TYPES, describe
from departure import uncertain
from keeper_commands import aliases, compact, room_scope, inspection


def state_request(v, question, focus):
    """A room name or a model rewrite alone is not a request for an inventory."""
    q = compact(question)
    if focus or re.search(r"离线|断开|掉线|不在线|出门|外出|离家|门锁|门窗|窗户|锁好|锁上",q):
        return True
    ids,word = room_scope(v,q)
    target = re.search(r"设备|电器|灯|门|窗|照度|光照强度|光线强度|家里还有什么|什么还在",q)
    named = any(compact(d["name"]) in q for d in v["devices"])
    kind = any(alias in q for k in TYPES for alias in aliases(k))
    if not (target or named or kind):
        return ids is not None and bool(re.search(r"有哪些|有什么|状态|哪几|开着|亮着|在运行|在工作|情况|怎么样|在线",q))
    if inspection(q) or re.search(r"列出|显示|所有|全部|清单|列表|在线|开关|在转|运行|亮着|多亮|亮度|色温|音量|温度|湿度|有哪些|有什么|怎么样|情况",q):
        return True
    obj = q.removeprefix(word).lstrip("的").rstrip("呢?")
    return (obj in ("设备","电器","灯","灯光","照度") or
            any(obj in aliases(k) for k in TYPES) or
            any(compact(d["name"]) in (obj,q) for d in v["devices"]))


def select_devices(v, question, normalized="", focus=""):
    devices = v["devices"]
    if focus:
        return [d for d in devices if d["id"]==focus]
    text = compact(question)
    room_ids,_ = room_scope(v,text)
    if room_ids is not None:
        devices = [d for d in devices if d["room"] in room_ids or
                   (not room_ids and compact(d["name"]) in text)]
    if re.search(r"照度|光照强度|光线强度",text):
        return [d for d in devices if d["kind"]=="lux"]
    for phrase in (text,compact(normalized)):
        if not phrase:
            continue
        named = [d for d in devices if compact(d["name"]) in phrase]
        named = [d for d in named if not any(d["name"]!=n["name"] and d["name"] in n["name"] for n in named)]
        kinds = {kind for kind in TYPES if any(alias in phrase for alias in aliases(kind))}
        # A generic category may have one device named exactly like the category
        # and others with custom names. Include all of them for a list question.
        if named and not (kinds and re.search("哪些|哪几|所有|几台|全部",text)):
            return named
        if kinds:
            return [d for d in devices if d["kind"] in kinds]
        if "灯" in phrase:
            return [d for d in devices if d["kind"] in LIGHTS]
        if re.search(r"设备|电器|家里还有什么|什么还在",phrase):
            return devices
    if room_ids is not None:
        return devices
    return None


OCCUPANCY = re.compile(r"(?:请|帮我|看看|查一下|现在|目前|家里|全屋|还有|还|到底|我们家|家中)*(?:有人(?:在家|在)?|有没(?:有)?人(?:在家)?|有几个人(?:在家)?|几个人在家|有多少人(?:在家)?|没人(?:在家)?)(?:吗|呢|嘛|么)?\??$")
REASON = re.compile("为什么|怎么突然|为何|怎么自己|什么原因|谁(?:把|开|关|动|调)")


def explain(v,question,focus=""):
    """Use only the caller's filtered event and report snapshots. Do not infer causality."""
    q=compact(question)
    reply=dict(mode="fallback",stamp=v["clock"]["stamp"],rows=[],devices=[],evidence=[])
    if OCCUPANCY.fullmatch(q):
        sensor=next((d for d in v["devices"] if d["kind"]=="people"),None)
        if not sensor:
            return dict(reply,answer="当前没有可查看的全屋人数探测器，无法判断是否有人在家。")
        count=sensor["values"].get("people")
        if uncertain(sensor) or count is None:
            return dict(reply,answer="人数探测器暂时没有有效读数，无法确认家中是否有人。")
        keeper=v["keeper"]
        if keeper.get("guard",{}).get("disputed") or (count==0 and any(
                m["state"]=="在家" for m in keeper.get("presence",[]))):
            return dict(reply,answer="成员标记与人数读数不一致，请先核实在家状态。")
        text=f"全屋探测器当前检测到 {count} 人。" if count else "全屋探测器目前没有检测到人，不能据此确认所有人都已离家。"
        if sensor.get("sampled") is not None:
            sampled=datetime.fromtimestamp(sensor["sampled"],zone(v["home"]["zone"]))
            text+=sampled.strftime(" 采样时间为 %m月%d日 %H:%M:%S（家庭时间）。")
        return dict(reply,answer=text,evidence=[sensor["name"]+f" · {count} 人"])
    if not REASON.search(q) or not re.search("开|关|启动|调温|调高|调低|亮了|灭了|运行",q) or "守护" in q:
        return None
    if not focus and not (re.search("灯|设备|电器",q) or any(
            d["name"] in q or any(k in q for k in aliases(d["kind"])) for d in v["devices"])):
        return None
    ids={d["id"] for d in select_devices(v,q,focus=focus) or []}
    switch="电源 关" if re.search("关|灭了",q) else "电源 开" if re.search("开|启动|亮了",q) else ""
    for e in v["logs"]:
        if e["device"] not in ids or e["action"].startswith("授权 · "):
            continue
        if switch and switch not in e["action"]:
            continue
        if "自动" in q and e["actor"]!="自动化":
            continue
        failed=bool(re.search("没|失败|不了|不能",q))
        if failed==(e["result"]=="成功") or e["stamp"]>v["clock"]["stamp"]+1:
            continue
        when=datetime.fromtimestamp(e["stamp"],zone(v["home"]["zone"])).strftime("%m月%d日 %H:%M")
        report=next((r for r in v["reports"] if r["id"]==e["run"]),None)
        cause=e["actor"]
        if report:
            cause+=f'运行了「{report["name"]}」，{report["summary"]}'
            reply["evidence"]=report["checks"]
            if any(r["id"]==report.get("rule") and r["rule"] for r in v["rules"]):
                reply["relatedRules"]=[report["rule"]]
        answer=f'最近一次相关记录在{when}。{cause}，{e["name"]}的操作为「{e["action"]}」，结果为{e["result"]}。'
        if reply["evidence"]:
            answer+="\n当时的判断依据为"+"，".join(reply["evidence"][:4])+"。"
        elif e["run"] and not report:
            answer+="当前可见记录不包含具体触发条件。"
        return dict(reply,answer=answer,focusId=e["device"])
    return dict(reply,answer="最近可见的记录中没有找到对应操作，暂时无法确认原因。")


def room_check(v,question):
    """Summarise visible risks for a room-wide check, keeping details as evidence."""
    q = compact(question).rstrip("?")
    match = re.fullmatch(r"(?:请|麻烦|你|帮我|给我)*(?:检查|看一看|看看|查看|查查)(?:一下|下)?(.+?)(?:的情况|的设备|的状态|吧)?",q)
    if not match:
        return None
    ids,word = room_scope(v,match[1])
    if not ids or len(ids)!=1 or word!=match[1]:
        return None
    room = next(r for r in v["rooms"] if r["id"] in ids)
    devices = [d for d in v["devices"] if d["room"] in ids]
    details,attention,normal = [],[],[]
    for d in devices:
        name,s = d["name"],d["values"]
        details.append(name+" · "+(uncertain(d) or describe(s) or "暂无读数"))
        if reason:=uncertain(d):
            attention.append(f"{name}{reason}，请现场核实")
        elif s.get("stage")=="工作":
            attention.append(name+"正在烹饪，请留意进度")
        elif s.get("open") or s.get("contact"):
            attention.append(name+"开着，请检查是否需要关闭")
        elif s.get("locked") is False:
            attention.append(name+"未锁，请确认是否需要上锁")
        elif d["kind"]=="contact" and "contact" not in s:
            attention.append(name+"暂无读数，请现场核实")
        elif d["kind"]=="plug" and s.get("power"):
            attention.append(name+"正在供电，请检查接入的电器是否还需要用电")
        elif s.get("stage"):
            normal.append(name+s["stage"])
        elif d["kind"]=="fridge" and "cold" in s and "frozen" in s:
            normal.append(f"{name}冷藏 {s['cold']}℃、冷冻 {s['frozen']}℃")
        elif "power" in s:
            normal.append(name+("已开" if s["power"] else "已关"))
    title = room["name"]
    if not devices:
        answer = title+"暂无可查看的设备，建议现场检查。"
    else:
        answer = f"已检查{title}的 {len(devices)} 台可见设备，"
        answer += f"有 {len(attention)} 项需要留意。\n"+"。".join(attention)+"。" if attention else "未发现设备报警或连接异常。"
        if normal:
            answer += "\n"+"，".join(normal[:3])+"。"
        if room.get("kind",title)=="厨房":
            answer += "\n离开厨房前，建议现场确认灶火已关。"
    return dict(answer=answer,mode="fallback",stamp=v["clock"]["stamp"],evidence=details,devices=[],rows=[])


def power_answer(v,question,rooms,focus,intent):
    q = compact(question)
    if re.search("亮度|色温|温度|湿度|音量|风速|开度|离线|断开|掉线|在线|出门|离家|外出|门锁|门窗|窗户|窗帘|窗纱|锁上",q):
        return None
    kind = intent.intent if intent else ""
    if not re.search(
            "开|关|亮|灭|在转|转着|运转|运行|工作|启动|电源|状态|用着|通电|现在呢",q):
        return None
    selected = select_devices(v,q,intent.text if intent else "",focus)
    if selected is None:
        return None
    devices = [d for d in selected if "power" in d["values"] or "cleaning" in d["values"]]
    if selected and not devices:
        return None
    reply = dict(mode="fallback",stamp=v["clock"]["stamp"],rows=[],evidence=[],devices=[])
    if not devices:
        return dict(reply,answer="在指定范围内没有找到匹配的可见设备，请核对房间或设备名称。")
    if len(devices)==1:
        reply["focusId"] = devices[0]["id"]
    listing = bool(re.search("哪些|哪几|哪台|哪盏|几台|几盏|还有什么|有什么",q))
    filtering = listing or (kind in ("查开启","查关闭") and len(devices)>1 and not re.search("是否|是不是|有没有|开没开|吗",q))
    want_on = kind!="查关闭"
    if re.search("没关|未关|还在|开着|开启的|亮着",q):
        want_on = True
    elif re.search("没开|未开|关闭|关着|灭着|没亮",q):
        want_on = False
    if not re.search("开|关|亮|灭|运行|转|工作|启动|通电|用着",q) and kind not in ("查开启","查关闭"):
        filtering = False
    unknown = active = 0
    for d in devices:
        room = rooms.get(d["room"],"未分配")
        reason = uncertain(d)
        on = d["values"].get("power",d["values"].get("cleaning"))
        if reason or type(on) is not bool:
            status = (reason or "暂无读数")+"，待核实"
            unknown += 1
        else:
            active += int(on)
            if filtering and on!=want_on:
                continue
            status = ("亮着" if on else "已关") if d["kind"] in LIGHTS else ("已开启" if on else "已关闭")
        reply["rows"].append(dict(title=d["name"],detail=room,status=status,device=d["id"],
                                  attention=bool(reason) or type(on) is not bool))
        reply["evidence"].append(f'{room} · {d["name"]}，{status}')
        reply["devices"].append(dict(id=d["id"],status=("灯具 " if d["kind"] in LIGHTS else "")+status))
    if not filtering and len(devices)==1:
        d = devices[0]
        room = rooms.get(d["room"],"")
        label = (room+"的" if room and not d["name"].startswith(room) else "")+d["name"]
        answer = label+"当前"+reply["rows"][0]["status"]+"。"
    else:
        inactive = len(devices)-active-unknown
        kinds = {d["kind"] for d in devices}
        lights = kinds.issubset(LIGHTS)
        label = "灯" if lights else TYPES[devices[0]["kind"]]["name"].removeprefix("智能") if len(kinds)==1 else "设备"
        unit = "盏" if lights else "台"
        if filtering:
            count = active if want_on else inactive
            state = "开启" if want_on else "关闭"
            answer = f"有 {count} {unit}{label}处于{state}状态。" if count else f"没有确认{state}的{label}。"
            if not count and not unknown:
                opposite = "关闭" if want_on else "开启"
                answer = f"目前没有{state}的{label}，{len(devices)} {unit}均已{opposite}。"
        else:
            answer = f"{label}中有 {active} {unit}开启，{inactive} {unit}关闭。"
        if unknown:
            answer += f"还有 {unknown} {unit}待核实。"
    return dict(reply,answer=answer)
