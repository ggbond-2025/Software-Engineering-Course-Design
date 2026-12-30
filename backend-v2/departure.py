"""Read-only departure checks shared by the live view and direct answers."""
from catalog import LIGHTS


def uncertain(device):
    result = (device["last"] or {}).get("result")
    if device["issue"]:
        return device["issue"]
    if result in ("处理中", "响应超时"):
        return "指令" + result
    return ""


def checks(devices):
    groups = []

    def check(key, title, fields, alert_value, alert, normal, unit):
        items = []
        problems = unknown = 0
        for d in devices:
            if d["kind"] not in fields:
                continue
            value = d["values"].get(fields[d["kind"]])
            reason = uncertain(d)
            if reason or type(value) is not bool:
                status = (reason or "暂无读数") + "，待核实"
                unknown += 1
            elif value is alert_value:
                status = alert
                problems += 1
            else:
                status = normal
            items.append(dict(id=d["id"], status=status, attention=status != normal))
        count = len(items)
        if not count:
            summary = "无可见" + title
        elif problems or unknown:
            parts = []
            if problems:
                parts.append(f"{problems} {unit}{alert}")
            if unknown:
                parts.append(f"{unknown} {unit}待核实")
            summary = "，".join(parts)
        else:
            summary = f"{count} {unit}{normal}"
        groups.append(dict(key=key, title=title, summary=summary, items=items))

    check("lights", "灯具", dict.fromkeys(LIGHTS, "power"), True, "亮着", "已关", "盏")
    check("locks", "门锁", {"smartDoor": "locked", "smartLock": "locked"}, False, "未锁", "已锁", "把")
    check("openings", "门窗读数", {"smartDoor": "open", "contact": "contact"}, True, "打开", "已关", "处")
    offline = [dict(id=d["id"], status=d["issue"], attention=True) for d in devices if d["issue"]]
    summary = f"{len(offline)} 台离线或断开" if offline else (f"{len(devices)} 台在线" if devices else "无可见设备")
    groups.append(dict(key="offline", title="设备连接", summary=summary, items=offline))
    return groups
