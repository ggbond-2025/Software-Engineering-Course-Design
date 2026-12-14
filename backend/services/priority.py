"""同一套规则用于预览、动作到期及网关实际取指。"""

import time

from backend.models import control_store as store


def active_trip(db, house):
    return db.execute('''SELECT t.*,i.at FROM guard_trips t JOIN guard_inspections i USING(id)
        WHERE i.houseId=? AND t.ended IS NULL ORDER BY i.at DESC LIMIT 1''', (house,)).fetchone()


def retained(db, trip, kind, target):
    return bool(trip and db.execute('''SELECT 1 FROM guard_choices WHERE inspectionId=? AND kind=? AND target=?''',
                                   (trip['id'], kind, target)).fetchone())


def conflict(db, house, device, source, scene=None, now=None):
    if source not in ('scene-schedule', 'scene-sensor', 'environment', 'countdown'):
        return None
    now = time.time() if now is None else now
    reservation = db.execute('''SELECT * FROM household_plans WHERE houseId=? AND kind='reserve' AND target=?
                               AND start<=? AND end>? AND due IS NOT NULL''', (house, device, now, now)).fetchone()
    if reservation:
        from backend.services import control
        row = store.find_device(db, house, device)
        route = store.route(db, house, device)
        if row and route and route['id'] == reservation['mapping'] and control.allowed(db, row, reservation['username']):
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
