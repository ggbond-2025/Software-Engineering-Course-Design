"""根据动作定义和当前读数作决定。此层不访问数据库、网关或系统时钟。"""

from backend.models.validation import boolean, check, fields, number, string


def climate_limits(season):
    return (18, 22) if season == "winter" else (24, 28)


def climate_range_text(season):
    low, high = climate_limits(season)
    label = "冬季" if season == "winter" else "夏季"
    return f"{label}范围 {low}～{high} ℃"


def plan_actions(definitions, now):
    check(
        isinstance(definitions, list) and 0 < len(definitions) <= 100,
        "actions",
        "请配置场景设备",
    )
    plan = []
    for entry in definitions:
        fields(entry, ("deviceId", "values", "climate", "delay", "onlyIfVacant"), "action")
        device = string(entry.get("deviceId"), "deviceId")
        delay = number(entry.get("delay", 0), "delay")
        check(0 <= delay <= 86400, "delay", "延时范围为 0 至 86400 秒")
        if "climate" in entry:
            check("values" not in entry, "values", "温控动作根据读数计算参数")
            climate = entry["climate"]
            fields(climate, ("season", "outdoor", "fixedTarget"), "climate")
            check(
                climate.get("season") in ("spring", "summer", "autumn", "winter"),
                "season",
                "请选择季节",
            )
            if climate.get("outdoor") is not None:
                number(climate["outdoor"], "outdoor")
            if climate.get("fixedTarget") is not None:
                target = number(climate["fixedTarget"], "fixedTarget")
                low, high = climate_limits(climate["season"])
                check(low <= target <= high, "fixedTarget", "目标温度超出本季范围")
            settings = {"climate": climate}
        else:
            settings = entry.get("values")
            check(isinstance(settings, dict) and settings, "values", "设备参数不能为空")
            check("climate" not in settings, "climate", "无此能力权限", 403)
        vacancy = boolean(entry.get("onlyIfVacant", False), "onlyIfVacant")
        check(not vacancy or settings == {"power": False}, "onlyIfVacant", "仅可用于按无人条件关闭照明")
        plan.append({"deviceId": device, "settings": settings, "due": now + delay, "onlyIfVacant": vacancy})
    return plan


def threshold_matches(value, direction, threshold):
    return value < threshold if direction == "below" else value > threshold


def climate_decision(config, readings, power):
    season = config["season"]
    if season in ("spring", "autumn"):
        return None, "过渡季建议自然通风，保持空调状态"
    indoor = readings.get("temperature")
    humidity = readings.get("humidity")
    # 旧场景定义可能保存室外温度，执行时只用当前房间的有效采样。
    outdoor = readings.get("outdoor")
    missing = [
        label
        for label, value in (
            ("室温", indoor),
            ("室外温度", outdoor),
            ("湿度", humidity),
        )
        if value is None
    ]
    if missing:
        return None, "缺少" + "、".join(missing) + "，暂停温控"

    heating = season == "winter"
    target = config.get("fixedTarget")
    adjustments = []
    if target is None:
        if heating:
            target = 20
            if indoor <= 15:
                target += 1
                adjustments.append("室内较冷 +1 ℃")
            if outdoor <= 3:
                target += 1
                adjustments.append("室外较冷 +1 ℃")
            if humidity <= 45:
                target -= 1
                adjustments.append("湿度较低 −1 ℃")
        else:
            target = 27
            if indoor >= 30:
                target -= 1
                adjustments.append("室温偏高 −1 ℃")
            if outdoor >= 34:
                target += 1
                adjustments.append("室外较热 +1 ℃")
            if humidity >= 70:
                target -= 1
                adjustments.append("湿度偏高 −1 ℃")
        low, high = climate_limits(season)
        target = max(low, min(high, target))
        basis = "季节基准 " + ("20" if heating else "27") + " ℃"
    else:
        basis = "采用固定目标"
    if heating:
        if indoor <= target - 1:
            power = True
        elif indoor >= target:
            power = False
    else:
        if indoor >= target + 1:
            power = True
        elif indoor <= target:
            power = False
    mode = "制热" if heating else "制冷"
    reason = (
        f"室内 {indoor} ℃、室外 {outdoor} ℃、湿度 {humidity}%，{mode}目标 {target} ℃"
    )
    reason += "（" + "，".join([basis, *adjustments, climate_range_text(season)]) + "）"
    return {"power": power, "acMode": mode, "roomTemperature": target}, reason
