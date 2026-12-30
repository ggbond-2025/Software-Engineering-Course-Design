"""Away guard lifecycle. Durations use household time, outages use wall time."""
CONFIRM_SECONDS = 180
OUTAGE_SECONDS = 30


def conflict(people, watching, at_home):
    return people is not None and ((people > 0 and watching) or (people == 0 and at_home))


def restore_legacy(db, rid, s):
    """An active pre-upgrade guard has no start stamp. Read its journal once."""
    if "guard" not in s or "startedAt" in s:
        return
    entries = db.rows("""SELECT stamp,summary FROM runs WHERE rule=? AND
        (summary LIKE '守护开始%' OR summary LIKE '守护结束%' OR summary LIKE '守护中断%')
        ORDER BY id DESC LIMIT 2""", rid)
    s["startedAt"] = s.get("since")
    if entries and entries[0]["summary"].startswith("守护开始"):
        s["startedAt"] = entries[0]["stamp"]
        if len(entries)==2 and entries[1]["summary"].startswith("守护中断"):
            s.update(missingAt=entries[1]["stamp"], recoveredAt=s["startedAt"], recovery="守护已恢复")


def transition(s, empty, disputed, now, wall):
    """Return a single journal entry, if needed. Only a verified return releases guard."""
    if disputed:
        s.pop("since", None)
        s.pop("missingSince", None)
        s.pop("degraded", None)
        if "disputedAt" not in s:
            s.update(disputedAt=now,reportedHome=empty)
            return "守护暂停 · 成员状态与人数读数不一致"
        return
    if empty is None:
        s.pop("since", None)
        if "missingSince" not in s:
            s.update(missingSince=wall, missingAt=now)
        if wall - s["missingSince"] >= OUTAGE_SECONDS and not s.get("degraded"):
            s["degraded"] = True
            return "守护异常 · 人数读数持续不可用，请检查连接"
        return

    disputed_at = s.pop("disputedAt", None)
    resolved = disputed_at is not None
    missing_since = s.pop("missingSince", None)
    prolonged = s.pop("degraded", False)
    # New households may spend the first tick waiting for their first sample.
    observed = s.get("observed") or "guard" in s or prolonged
    s["observed"] = True
    ended = False
    if empty is False:
        s.pop("since", None)
        if "guard" in s:
            del s["guard"]
            s.pop("startedAt", None)
            s.pop("recoveredAt", None)
            s["endedAt"] = now
            ended = True
    elif "guard" not in s:
        s.setdefault("since", now)
    if resolved or (missing_since is not None and observed):
        s["recoveredAt"] = now
        s["recovery"] = "成员状态已确认" if resolved else "人数读数已恢复"
        if resolved:
            s["missingAt"] = disputed_at
        else:
            seconds = max(1, round(wall - missing_since))
            s["recovery"] += f"（失联约 {seconds} 秒，按实际时间计算）"
        if ended:
            return "守护结束 · 已有人回家 · " + s["recovery"]
        return s["recovery"] + (" · 继续本次守护" if "guard" in s else " · 重新确认离家" if empty else " · 家中有人")
    if ended:
        return "守护结束 · 已有人回家"


def phase(s):
    if "missingSince" in s:
        return "守护异常" if s.get("degraded") else "等待恢复"
    if "disputedAt" in s:
        return "守护异常"
    if "guard" in s:
        return "守护中"
    if "since" in s:
        return "离家确认中"
    return "守护结束" if "endedAt" in s else "未开启"


def status(s):
    label = phase(s)
    if "missingSince" in s:
        detail = ("人数读数已连续 30 秒不可用，请检查网关和人数探测器。" if s.get("degraded")
                  else "暂时没有人数读数，正在等待连接恢复。")
        detail += "本次守护已保留，恢复后不重复操作。" if "guard" in s else "恢复后重新确认是否无人。"
        return dict(phase=label, since=s["missingAt"], level="重要" if s.get("degraded") else "提示",
                    inspecting="guard" in s, detail=detail)
    if "disputedAt" in s:
        reason = "有成员标记在家，但探测器显示无人。" if s.get("reportedHome") else "成员已确认离家，但探测器显示有人。"
        return dict(phase=label, since=s["disputedAt"], level="重要", disputed=True,
                    detail=reason+"相关自动操作已暂停，请核对成员状态和人数读数。")
    if label == "守护中":
        since, detail = s.get("startedAt", s.get("since")), "正在检查门锁、门窗与运行中的设备。"
    elif label == "离家确认中":
        since, detail = s["since"], "连续 3 分钟无人后开始守护，按家庭时间计算。"
    elif label == "守护结束":
        since, detail = s["endedAt"], "已确认有人回家。"
    else:
        since, detail = None, "等待家中无人。"
    result = dict(phase=label, since=since, level="提示", detail=detail)
    if "recoveredAt" in s:
        result.update(recoveredAt=s["recoveredAt"], interruptedAt=s["missingAt"], recovery=s["recovery"])
    return result
