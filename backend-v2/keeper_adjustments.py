"""Interpret relative requests without asking the model to invent a setpoint."""
import re
from dataclasses import dataclass

from catalog import CAPS


@dataclass(frozen=True)
class Change:
    field: str
    direction: int
    small: bool
    amount: int | None
    unit: str


# One direction can apply to several controls. Resolve generic words like
# “调高” only after the device or a specific property has been identified.
PROPERTIES = {"亮度":"brightness", "灯光亮度":"brightness", "目标温度":"target", "温度":"target",
              "音量":"volume", "声音":"volume", "声儿":"volume", "风速":"fan", "风力":"fan",
              "风量":"fan", "风":"fan", "吸力":"suction", "开度":"curtain", "高度":"deskHeight",
              "色温":"kelvin"}
STEPS = {"brightness":10, "volume":10, "curtain":10, "sheer":10, "kelvin":300,
         "target":1, "fan":1, "suction":1, "deskHeight":5}
WORDS = {
    "brightness": ("亮|明亮|亮堂|亮堂堂", "暗|暗淡|柔和|柔"),
    "target": ("暖和|暖|热", "凉快|凉|冷"),
    "volume": ("大声|响", "小声|轻|安静"),
    "curtain": ("拉开|打开|开", "合上|拉上|合拢|关"),
    "": ("大|高|升高|提高|增加|升|加|强|快|往上调|往上", "小|低|降低|减少|降|减|弱|慢|往下调|往下"),
}
DIRECTIONS = {word:(key,sign) for key,pair in WORDS.items()
              for sign,words in zip((1,-1),pair) for word in words.split("|")}
_VERBS = re.compile(r"(?:再|稍微|稍|略微|略|稍为|给我|帮我|往上|往下|调节|调整|调得|调的|调到|(?<!空)调|弄得|弄|整|变得|变|放|开得|开|关|拉得|拉|往|,)+$")
_CHANGE = re.compile(
    r"(?P<word>"+ "|".join(sorted(DIRECTIONS,key=len,reverse=True)) +r")"
    r"(?P<degree>一点点|一丢丢|一丁点|一点|一些|点点|点|些|"
    r"(?P<amount>\d{1,3}|一百|[一二三四五六七八九]?十[一二三四五六七八九]?|[一两二三四五六七八九])(?P<unit>度|档|%|厘米|K))?儿?$")


def number(text):
    if text.isdigit():
        return int(text)
    digits = "零一二三四五六七八九"
    if text=="一百":
        return 100
    if "十" in text:
        tens,ones = text.split("十")
        return 10*digits.index(tens or "一")+digits.index(ones or "零")
    return digits.index(text.replace("两","二"))


def parse(text):
    match = _CHANGE.search(text)
    if not match:
        return None
    prefix = text[:match.start()]
    name = _VERBS.sub("",prefix)
    modifiers = prefix[len(name):]
    if not match["degree"] and not modifiers:
        return None
    # A bare switch instruction such as “窗帘拉开” is absolute.
    if not match["degree"] and match["word"] in ("开","关","打开","拉开","拉上","合上"):
        return None
    key,sign = DIRECTIONS[match["word"]]
    for word in sorted(PROPERTIES,key=len,reverse=True):
        if name.endswith(word):
            prop = PROPERTIES[word]
            if key and key!=prop:
                return None
            name,key = name[:-len(word)],prop
            break
    name = _VERBS.sub("",name).rstrip("的")
    small = bool(re.search("稍|略|一点点|丢丢|丁点|点点",text[len(name):]))
    amount = match["amount"]
    return name,Change(key,sign,small,number(amount) if amount else None,match["unit"] or "")


def values(device, name, change):
    keys = device["keys"]
    key = change.field or next((k for k in ("brightness","target","volume","curtain","deskHeight","fan","suction")
                                 if k in keys),None)
    if key=="curtain" and ("窗纱" in name or "纱帘" in name):
        key = "sheer"
    if key not in keys or key not in STEPS:
        raise ValueError("这台设备不支持这样的调节，请核对设备和调节项目。")
    cap = CAPS[key]
    unit = {"度":"℃","厘米":"cm"}.get(change.unit,change.unit)
    if unit and cap["unit"].strip()!=unit:
        raise ValueError(f'请用 {cap["unit"]} 表示{cap["name"]}的调节幅度。')
    current = device["values"].get(key)
    if type(current) is not int:
        raise ValueError("还没有可靠的当前读数，暂时无法调节。")
    delta = change.amount
    if delta is None:
        delta = max(1,STEPS[key]//2) if change.small else STEPS[key]
    result = max(cap["min"],min(cap["max"],current+change.direction*delta))
    if result==current:
        raise ValueError(f'{device["name"]}的{cap["name"]}已经是 {current}{cap["unit"]}，无需继续调节。')
    return key,result
