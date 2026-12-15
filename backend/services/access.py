"""按当前房屋的成员资格授权，向管理员提供记录，按现权筛选设备历史。"""

import json

from backend.core.database import new_id
from backend.models import access_store as store
from backend.models import control_store
from backend.models.validation import Problem, check, fields
from backend.services import control, journal


def target_name(db, house, kind, target):
    if kind == "room":
        return store.room_name(db, house, target)
    if kind == "device":
        row = control_store.find_device(db, house, target)
        if row and not row["removedAt"]:
            return row["name"]
    if kind == "scene":
        row = control_store.active_scene(db, house, target)
        if row:
            return row["name"]
    return None


def change_grant(db, info, payload=None, key=None):
    house = info["houseId"]
    operator = info["username"]
    revoking = key is not None
    if revoking:
        grant = store.find_grant(db, house, key)
        details = dict(grant) if grant else {}
    else:
        details = payload if isinstance(payload, dict) else {}
    user = details.get("username")
    if not revoking and (not isinstance(user, str) or not control_store.role(db, house, user)):
        user = None
    kind = details.get("kind")
    if kind not in ("room", "device", "scene"):
        kind = None
    target = details.get("target")
    name = target_name(db, house, kind, target) if isinstance(target, str) else None
    # 撤权采用原授权中的本屋编号，即使目标已移除也要保留。
    if not revoking and name is None:
        target = None
    event = dict(action="revoke" if revoking else "grant", username=user,
                 kind=kind, target=target, targetName=name)
    try:
        check(info["role"] == "admin", "role", "需要当前房屋的管理权限", 403)
        if revoking:
            check(details, "grant", "找不到授权", 404)
        else:
            fields(payload, ("username", "kind", "target"), "grant")
            check(user, "username", "目标尚未入屋")
            check(target, "target", "本屋中找不到授权目标")
            key = store.grant_id(db, house, user, kind, target)
            if key:
                return {"id": key}
            if kind == "device":
                control.check_configuration_device(db, house, target, "target", require_enabled=False)
    except Problem as error:
        # 校验期间不写 grants。把错误返回给接口层，事务提交后再回复，保留失败记录。
        result = "denied" if error.status == 403 else "failed"
        store.audit(db, house, "grant", key if revoking and details else "", event, operator, result)
        return error
    if revoking:
        store.delete_grant(db, house, key)
    else:
        key = new_id("grant")
        store.add_grant(db, key, house, user, kind, target)
    store.audit(db, house, "grant", key, event, operator)
    journal.record(db, house, operator, 'management', ('撤销授权 · ' if revoking else '授权 · ') + user + ' · ' + target)
    return {"id": key}


def grant_history(db, house):
    history = []
    legacy = {}
    for row in store.grant_changes(db, house):
        value = json.loads(row["value"])
        if row["kind"] == "clear-grants":
            value = dict(action="clear", username=row["target"], kind=None, target=None, targetName=None)
        elif isinstance(value, list):
            # 旧版只在变更成功后记账，新增存三元组，撤销仅存同一授权编号和 null。
            user, kind, target = value
            legacy[row["target"]] = value
            value = dict(action="grant", username=user, kind=kind, target=target, targetName=None)
        elif value is None:
            user, kind, target = legacy.get(row["target"], (None, None, None))
            value = dict(action="revoke", username=user, kind=kind, target=target, targetName=None)
        history.append(dict(value, operator=row["operator"], createdAt=row["createdAt"],
                            result=row["result"] or "success"))
    history.reverse()
    return history


def state_history(db, info, device):
    house = info["houseId"]
    caps = control.allowed(db, control.device_row(db, house, device), info["username"])
    check(caps, "role", "无权查看设备历史", 403)
    history = []
    for row in control_store.state_history(db, house, device):
        show_author = info["role"] == "admin" or row["username"] == info["username"]
        values = json.loads(row["state"])
        history.append(dict(
            at=row["at"], source=row["source"], seq=row["seq"],
            username=row["username"] if show_author else None,
            commandSource=row["commandSource"] if show_author else None,
            values={key: value for key, value in values.items() if key in caps},
        ))
    return history
