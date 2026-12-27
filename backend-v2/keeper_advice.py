"""Personal suggestions from current authorized readings. No control happens here."""
from hashlib import sha256

from departure import uncertain

FIELDS = ("brightness","kelvin","target","acMode","fan","volume","curtain","sheer","suction","deskHeight")


def recommendations(v):
    desk = v["keeper"]
    guard = desk["guard"]
    away = bool(desk["watch"] or guard["phase"]=="守护中")
    disputed = guard["phase"] in ("守护异常","等待恢复","离家确认中")
    rooms = {r["id"]:r["name"] for r in v["rooms"]}
    devices = [d for d in v["devices"] if not uncertain(d)]
    vacant = v["home"]["mode"] in ("离家","度假") or any(d["values"].get("people")==0 for d in devices)
    tips = []

    def add(kind,device,title,why,values=None):
        key = sha256((kind+":"+device["id"]).encode()).hexdigest()
        tips.append(dict(key=key,device=device["id"],title=title,why=why,values=values))

    for d in devices:
        did,room,values = d["id"],d["room"],d["values"]
        name = rooms.get(room,"全屋")
        pref = desk["presets"].get(did,{})
        if d["level"]!=2 or did in desk["retained"]:
            continue
        if away and not disputed and values.get("power") and d["kind"] in (
                "lamp","night","floorLamp","readingLamp","tv","speaker","airConditioner"):
            add("away",d,"建议关闭"+d["name"],"离家巡检中，这台设备仍在运行。",{"power":False})
            continue
        if away or disputed or vacant or room not in rooms:
            continue
        nearby = [s for s in devices if s["room"]==room]
        if d["kind"]=="airConditioner":
            opened = next((s for s in nearby if s["values"].get("contact") is True),None)
            air = v["environment"].get(room,{}).get("air",{}).get("value")
            if opened and values.get("power"):
                add("window",d,"请检查"+name+"的门窗",f'{opened["name"]}显示开启，{d["name"]}正在运行。请手动关闭门窗。')
            elif not opened and not values.get("power") and air is not None and air>=29:
                temp = pref.get("target",26)
                if temp<air:
                    source = "个人偏好" if "target" in pref else "默认建议"
                    add("warm",d,"建议开启"+d["name"],f"{name}室温 {air:g}℃，可按{source}制冷至 {temp}℃。",
                        dict(power=True,target=temp,acMode="制冷"))
        if "brightness" in values and values["power"] and values["brightness"]<100:
            lux = [s["values"]["lux"] for s in nearby if "lux" in s["values"]]
            if lux and max(lux)<100:
                target = min(100,max(values["brightness"]+10,pref.get("brightness",0)))
                add("dark",d,"建议调亮"+d["name"],f"{name}照度低于 100 lux，最高读数 {max(lux):g} lux。",
                    dict(brightness=target))
    return tips
