"""Shared seasonal setpoints. All inputs refer to the same household snapshot."""
from datetime import datetime

from environment import zone


def month(view):
    return datetime.fromtimestamp(view["clock"]["stamp"], zone(view["home"]["zone"])).month


def setpoint(month, indoor, outdoor, humidity, cool):
    summer = month in (6, 7, 8)
    winter = month in (12, 1, 2)
    season = "夏季" if summer else "冬季" if winter else "春季" if month <= 5 else "秋季"
    note = f"{season} · 室内 {indoor:g}℃、室外 {outdoor:g}℃"
    note += f"、湿度 {humidity:g}%" if humidity is not None else "、湿度未知，未修正"
    if not (summer or winter) and 16 <= outdoor <= 26 and (
            outdoor < indoor if cool else outdoor > indoor):
        return None, note + "，建议先自然通风，保持空调原状态"
    # An unusually hot winter room can still need cooling, and vice versa.
    if cool:
        target = (27 if summer else 25) - int(indoor >= 30) + int(outdoor >= 34)
        target -= int(humidity is not None and humidity >= 70)
        target = min(28, max(24, target))
    else:
        target = (20 if winter else 21) + int(indoor <= 15) + int(outdoor <= 3)
        target -= int(humidity is not None and humidity <= 45)
        target = min(22, max(18, target))
    return target, note + f"，{'制冷' if cool else '制热'}目标 {target}℃"


def automatic(month, indoor, outdoor, humidity, low=22, high=26, seasonal=True):
    if indoor is None or (seasonal and outdoor is None):
        return {}, "温度读数不全，跳过空调"
    if low <= indoor <= high:
        return {}, f"室温 {indoor:g}℃ 在舒适区内，保持空调原状态"
    cool = indoor > high
    if seasonal:
        target, note = setpoint(month, indoor, outdoor, humidity, cool)
    else:
        target, note = (low + high) // 2, "自定义温区中点"
    if target is None:
        return {}, note
    if (indoor - target if cool else target - indoor) < 1:
        return {}, note + "，尚未达到 1℃ 启动温差"
    return dict(power=True, acMode="制冷" if cool else "制热", target=target), note


def scene(action, view, device):
    if not action.adaptive:
        return action.values, ""
    env = view["environment"].get(device["room"], {})
    return automatic(month(view), env.get("air", {}).get("value"),
                     view["clock"].get("outdoor"), env.get("humidity", {}).get("value"))
