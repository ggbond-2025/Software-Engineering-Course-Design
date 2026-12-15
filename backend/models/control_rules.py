"""同一套规则用于预览、动作到期及网关实际取指。"""

import time

from backend.models import guardian_store
from backend.models import control_store as store


def allowed(db, row, user):
    house = row["houseId"]
    role = store.role(db, house, user)
    if not role:
        return {}
    caps = store.capabilities(db, row)
    if role == "admin" or store.has_device_grant(db, row, user):
        return caps
    if (
        row["icon"] == "lamp"
        and row["roomId"]
        and row["roomId"] == store.living_room(db, house)
    ):
        return {k: v for k, v in caps.items() if k in ("power", "brightness")}
    return {}


def active_trip(db, house):
    return guardian_store.active_trip(db, house)


def retained(db, trip, kind, target):
    return bool(trip and guardian_store.retained(db, trip['id'], kind, target))


def conflict(db, house, device, source, scene=None, now=None):
    if source not in ('scene-schedule', 'scene-sensor', 'environment', 'countdown'):
        return None
    now = time.time() if now is None else now
    reservation = guardian_store.reservation(db, house, device, now)
    if reservation:
        row = store.find_device(db, house, device)
        route = store.route(db, house, device)
        if row and route and route['id'] == reservation['mapping'] and allowed(db, row, reservation['username']):
            return '设备处于预约使用时段'
    return away_conflict(db, house, device, source, scene)


def away_conflict(db, house, device, source, scene):
    if source not in ('scene-schedule', 'scene-sensor', 'environment', 'countdown'):
        return None
    trip = active_trip(db, house)
    if not trip:
        return None
    if retained(db, trip, 'device', device):
        return '离家期间已选择保留该设备'
    if source == 'countdown' or scene and retained(db, trip, 'scene', scene):
        return None
    return '离家守护已暂停自动调节和未保留的场景'
