"""为参考户型配置手动场景，沿用导入时选择的物品和当前逻辑设备。"""

from backend.models import control_store as store
from backend.models.validation import check
from backend.services import control, strategy


EXAMPLES = {
    "家长回家": {
        "living-light": {"values": {"power": True, "brightness": 80}},
        "living-ac": {"climate": {"season": "summer"}},
    },
    "客厅观影": {
        "living-curtain": {"values": {"curtain": 0, "sheer": 0}},
        "living-light": {"values": {"power": True, "brightness": 15}},
        "living-tv": {"values": {"power": True, "volume": 20}, "delay": 2},
    },
    "儿童睡眠": {
        "child-curtain": {"values": {"curtain": 0, "sheer": 0}},
        "child-light": {"values": {"power": True, "brightness": 20, "kelvin": 2700}},
    },
    "清晨唤醒": {
        "child-curtain": {"values": {"curtain": 100, "sheer": 100}},
        "child-light": {"values": {"power": True, "brightness": 75, "kelvin": 4500}, "delay": 1},
    },
    "全家离家": {
        slot: {"values": {"power": False}}
        for slot in ("living-light", "living-floor-lamp", "living-tv", "living-ac",
                     "child-light", "master-light", "study-light")
    },
}


def add_examples(db, house, user, slots):
    check(slots, "layout", "请先导入参考户型并接入模拟电器。自绘户型可在「新建场景」中选用场景样例。", 409)
    existing = {row["name"] for row in store.house_scenes(db, house)}
    devices = {row["itemId"]: row["deviceId"] for row in store.visible_device_rows(db, house)}
    result = {"added": [], "existing": [], "unavailable": []}
    for name, actions in EXAMPLES.items():
        if name in existing:
            result["existing"].append(name)
            continue
        # 整个场景的目标都可用时才保存，避免遗漏动作或误选同名设备。
        definitions = []
        for slot, action in actions.items():
            device = devices.get(slots.get(slot))
            if not device or control.configuration_issue(db, house, device):
                result["unavailable"].append(name)
                break
            definitions.append(dict(action, deviceId=device))
        else:
            strategy.save_scene(db, house, user, {"name": name, "actions": definitions})
            result["added"].append(name)
    return result
