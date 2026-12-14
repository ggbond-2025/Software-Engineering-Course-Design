"""家具库、登记表单和交换文件使用同一套字段规则。"""

import json
import math
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config"
CATALOG = json.loads((CONFIG / "templates.json").read_text(encoding="utf-8"))
REGISTRY = json.loads((CONFIG / "capabilities.json").read_text(encoding="utf-8"))
ART = {entry["id"] for entry in CATALOG}


class Problem(Exception):
    def __init__(self, field, message, status=422):
        super().__init__(message)
        self.status = status
        self.detail = {"field": field, "message": message}


def check(condition, field, message, status=422):
    if not condition:
        raise Problem(field, message, status)


def record(value, field):
    check(isinstance(value, dict), field, "应填写一个对象")
    return value


def fields(value, allowed, field):
    record(value, field)
    for key in value:
        check(key in allowed, key, "不支持此字段")


def string(value, field):
    check(isinstance(value, str) and bool(value.strip()), field, "不能为空")
    return value.strip()


def identifier(value, field):
    key = string(value, field)
    check(
        key == value
        and key not in (".", "..")
        and "/" not in key
        and "\\" not in key
        and key.isprintable(),
        field,
        "编号须为有效的单段标识",
    )
    return key


def number(value, field):
    check(
        type(value) in (int, float)
        and abs(value) <= 1.7976931348623157e308
        and math.isfinite(value),
        field,
        "请填写有限数值",
    )
    return value


def boolean(value, field):
    check(type(value) is bool, field, "须为 true 或 false")
    return value


def capability(raw, index):
    path = f"capabilities[{index}]"
    record(raw, path)
    key = string(raw.get("key"), path + ".key")
    check(key in REGISTRY, path + ".key", "能力键尚未登记")
    base = REGISTRY[key]
    value_type = base["valueType"]
    check(
        raw.get("valueType") == value_type, path + ".valueType", "值类型与登记能力不符"
    )
    access = raw.get("access")
    check(
        access in ("read", "readWrite")
        and (access == "read" or base["access"] == "readWrite"),
        path + ".access",
        "读写方式无效，只读能力不能设为可写",
    )
    result = {"key": key, "valueType": value_type, "access": access}
    if value_type == "number":
        low = number(raw.get("min"), path + ".min")
        high = number(raw.get("max"), path + ".max")
        check(
            base["min"] <= low <= high <= base["max"],
            path + ".min",
            "请核对上下限及基础能力范围",
        )
        check(raw.get("unit") == base["unit"], path + ".unit", "单位与登记能力不符")
        result.update(min=low, max=high, unit=base["unit"])
    if value_type == "enum":
        options = raw.get("options")
        check(
            isinstance(options, list)
            and options
            and all(v in base["options"] for v in options),
            path + ".options",
            "请至少选择一个已登记的枚举值",
        )
        check(len(set(options)) == len(options), path + ".options", "枚举值重复")
        result["options"] = [v for v in base["options"] if v in options]
    fields(raw, result, path)
    return result


def template(raw):
    fields(
        raw,
        ("name", "category", "kind", "size", "icon", "images", "capabilities"),
        "template",
    )
    name = string(raw.get("name"), "name")
    category = string(raw.get("category"), "category")
    kind = raw.get("kind")
    check(kind in ("furniture", "device"), "kind", "请选择普通家具或智能电器")
    size = raw.get("size")
    check(isinstance(size, list) and len(size) == 3, "size", "请依次填写宽、深、高")
    for i, length in enumerate(size):
        check(number(length, f"size[{i}]") > 0, f"size[{i}]", "尺寸必须大于 0 米")
    icon = string(raw.get("icon"), "icon")
    check(icon in ART, "icon", "请选择有效的内置图标")
    images = raw.get("images")
    check(isinstance(images, list) and images, "images", "至少选择一张示意图")
    for pic in images:
        check(
            isinstance(pic, str) and pic.startswith("builtin/") and pic[8:] in ART,
            "images",
            "未找到内置示意图",
        )
    caps = raw.get("capabilities")
    check(isinstance(caps, list), "capabilities", "能力列表格式错误")
    check(
        bool(caps) == (kind == "device"),
        "capabilities",
        "电器需声明能力，普通家具应清空能力",
    )
    result = []
    keys = set()
    for i, entry in enumerate(caps):
        spec = capability(entry, i)
        check(spec["key"] not in keys, f"capabilities[{i}].key", "能力键重复")
        keys.add(spec["key"])
        result.append(spec)
    return {
        "name": name,
        "category": category,
        "kind": kind,
        "size": size,
        "icon": icon,
        "images": images,
        "capabilities": result,
    }


EDITABLE = ("name", "roomId", "x", "y", "angle", "placed", "enabled")


def item_note(value):
    check(isinstance(value, str) and len(value) <= 80, 'note', '请填写不超过 80 字的备注')
    return value.strip()


def item_values(raw, defaults=False):
    name = string(raw.get("name"), "name")
    room = raw.get("roomId")
    if room is not None:
        room = string(room, "roomId")
    for key in ("x", "y"):
        n = number(raw.get(key), key)
        check(
            0 <= n <= 9007199254740991 and int(n) == n,
            key,
            "坐标须为可精确保存的非负整数格点",
        )
    angle = number(raw.get("angle", 0 if defaults else None), "angle")
    placed = boolean(raw.get("placed", False if defaults else None), "placed")
    enabled = boolean(raw.get("enabled", True if defaults else None), "enabled")
    return {
        "name": name,
        **({"note": item_note(raw["note"])} if "note" in raw else {}),
        "roomId": room,
        "x": int(raw["x"]),
        "y": int(raw["y"]),
        "angle": angle,
        "placed": placed,
        "enabled": enabled,
    }


def values_ok(caps, values, writable):
    check(isinstance(values, dict) and values, "values", "设备参数不能为空")
    for key, value in values.items():
        cap = caps.get(key)
        check(
            cap and (not writable or cap["access"] == "readWrite"),
            key,
            "无此能力权限",
            403,
        )
        kind = cap["valueType"]
        valid = (
            kind == "boolean"
            and type(value) is bool
            or kind == "number"
            and type(value) in (int, float)
            and cap["min"] <= value <= cap["max"]
            or kind == "enum"
            and value in cap["options"]
        )
        check(valid, key, "设备参数超出范围")
