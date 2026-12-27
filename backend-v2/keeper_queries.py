"""Resolve state questions using visible entities and the latest confirmed readings."""
import re

from catalog import LIGHTS, TYPES
from departure import uncertain
from keeper_commands import aliases, compact, room_scope


def select_devices(v, question, normalized="", focus=""):
    devices = v["devices"]
    if focus:
        return [d for d in devices if d["id"]==focus]
    text = compact(question)
    room_ids,_ = room_scope(v,text)
    if room_ids is not None:
        devices = [d for d in devices if d["room"] in room_ids or
                   (not room_ids and compact(d["name"]) in text)]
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


def power_answer(v,question,rooms,focus,intent):
    q = compact(question)
    if re.search("亮度|色温|温度|湿度|音量|风速|开度|离线|断开|掉线|在线|出门|离家|外出|门锁|窗帘|窗纱|锁上",q):
        return None
    kind = intent.intent if intent else ""
    if kind not in ("查开启","查关闭") and not re.search(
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
