"""One contract for hardware, command validation, controls and rule operands."""
import json
from base import require
from db import ROOT


def value(name, default, low=None, high=None, unit="", options=None, mode="write"):
    return dict(name=name, default=default, min=low, max=high, unit=unit, options=options, mode=mode)


CAPS = {
    "power": value("电源", False),
    "brightness": value("亮度", 70, 0, 100, "%"),
    "kelvin": value("色温", 3500, 2700, 6500, "K"),
    "target": value("目标温度", 24, 16, 30, "℃"),
    "acMode": value("模式", "制冷", options=["制冷", "制热", "除湿"]),
    "fan": value("风速", 2, 1, 3, "档"),
    "air": value("空气温度", 25, -60, 80, "℃", mode="measure"),
    "humidity": value("相对湿度", 55, 0, 100, "%", mode="measure"),
    "lux": value("测点照度", 200, 0, 200000, " lux", mode="measure"),
    "people": value("全屋人数", 0, 0, 100, " 人", mode="measure"),
    "contact": value("门窗打开", False, mode="measure"),
    "open": value("门扇打开", False),
    "locked": value("门锁锁定", True),
    "curtain": value("窗帘开度", 80, 0, 100, "%"),
    "sheer": value("窗纱开度", 50, 0, 100, "%"),
    "pause": value("暂停移动", False, mode="action"),
    "volume": value("音量", 25, 0, 100, "%"),
    "playing": value("播放音乐", False),
    "cleaning": value("开始清扫", False),
    "suction": value("吸力", 2, 1, 3, "档"),
    "deskHeight": value("桌面高度", 80, 70, 120, " cm"),
    "recline": value("靠背角度", 0, 0, 60, "°"),
    "footrest": value("展开脚托", False),
    "portion": value("出食份量", 20, 5, 100, " g"),
    "feed": value("出食一次", False, mode="action"),
    "feeds": value("累计出食", 0, 0, 1000000000, " 次", mode="read"),
    "riceMode": value("烹饪模式", "待机", options=["待机","煮饭","保温"]),
    "stage": value("当前阶段", "待机", options=["待机","工作","保温"], mode="read"),
    "chill": value("冷藏设定", 4, 1, 8, "℃"),
    "freezer": value("冷冻设定", -18, -24, -12, "℃"),
    "eco": value("节能", False),
    "cold": value("冷藏实测", 4, -40, 50, "℃", mode="read"),
    "frozen": value("冷冻实测", -18, -40, 50, "℃", mode="read"),
}
# Only simple actuators can be declared alongside their drawing. Sensors and
# appliances with special permissions or simulated behavior keep explicit types.
LIB = json.loads((ROOT / "definitions/space.json").read_text(encoding="utf8"))
PROFILES = {"lamp": "power brightness kelvin", "switch": "power"}
LIGHTS = tuple(k for k,s in LIB.items() if s.get("deviceProfile")=="lamp")
TYPES = {}


def register(kind, name, keys, default=2):
    if kind in TYPES:
        raise ValueError("重复的设备类型 "+kind)
    TYPES[kind] = dict(name=name, keys=keys.split(), level=default)


for kind,spec in LIB.items():
    if "deviceProfile" in spec:
        register(kind, spec["name"], PROFILES[spec["deviceProfile"]])
register("airConditioner","智能立式空调","power acMode target fan air")
register("climate","温湿度传感器","air humidity",1)
register("lux","光照传感器","lux",1)
register("people","毫米波人数探测器","people",0)
register("contact","门窗传感器","contact",1)
register("camera","摄像头","",0)
register("curtain","电动窗帘窗纱","curtain sheer pause")
register("smartDoor","智能电动门","open locked")
register("smartLock","智能门锁","locked")
register("purifier","智能空气净化器","power fan")
register("tv","电视","power volume")
register("speaker","智能音箱","power playing volume")
register("robotVacuum","智能扫地机器人","cleaning suction")
register("liftDesk","电动升降桌","deskHeight")
register("recliner","电动躺椅","recline footrest")
register("feeder","智能宠物喂食器","portion feed feeds")
register("fridge","智能冰箱","chill freezer eco cold frozen")
register("riceCooker","电饭煲","riceMode stage")
IMAGES = ROOT / "examples/camera-images"


def images():
    return sorted(p.name for p in IMAGES.iterdir() if p.is_file() and not p.is_symlink()
                  and p.suffix.lower() in {".jpg",".jpeg",".png",".webp"}) if IMAGES.exists() else []


def initial(kind):
    require(kind in TYPES, "未知设备类型")
    return {k: CAPS[k]["default"] for k in TYPES[kind]["keys"] if CAPS[k]["mode"] != "action"}


def valid(key, v):
    c = CAPS[key]
    if c["options"]:
        return v in c["options"]
    if c["min"] is None:
        return type(v) is bool
    return type(v) in ((float,int) if c["mode"]=="measure" and key!="people" else (int,)) and c["min"]<=v<=c["max"]


def check(kind, values, physical=False):
    require(kind in TYPES and values, "请选择操作")
    if kind in LIGHTS and "temperature" in values:
        values = dict(values)
        values["kelvin"] = values.pop("temperature")
    for k,v in values.items():
        require(k in TYPES[kind]["keys"] and valid(k,v), "设备不支持该值",422)
        mode = CAPS[k]["mode"]
        require(mode == "write" or (mode=="action" and v is True) or
                (physical and mode=="measure"), "此属性为只读",403)
    return values


def describe(values):
    def label(k,v):
        c=CAPS[k]
        if c["mode"]=="action":
            return c["name"]
        return c["name"]+" "+(("开" if v else "关") if type(v) is bool else str(v)+c["unit"])
    return "、".join(label(k,v) for k,v in values.items())


def save_state(db, hid, state):
    db.execute("UPDATE hardware SET state=?,power=?,brightness=?,temperature=? WHERE id=?",
               (json.dumps(state),state.get("power",False),state.get("brightness"),state.get("kelvin"),hid))
