"""本屋日志。已有命令、回执和场景直接读取原记录，避免复制过时的执行结果。"""

import json
from backend.models import journal_store
from backend.models.journal_store import record

from backend.models import control_store as store
from backend.models.validation import check


def history(db, info, filters):
    from backend.services import control
    admin = info['role'] == 'admin'
    house, user = info['houseId'], info['username']
    offset = filters['offset']
    check(offset >= 0, 'offset', '页码无效')
    rows = journal_store.feed(db, dict({'source': ''}, **filters, house=house, user=user, admin=admin))
    result = []
    access = {}
    for raw in rows:
        entry = dict(raw)
        if entry['category'] == 'scene':
            run_id = entry['id'][1:]
            if entry['id'].startswith('a'):
                run_id = journal_store.action_run(db, run_id)[0]
            run = journal_store.run_scene(db, run_id, house)
            if not run or (not admin and not control.can_run(db, house, user, run['sceneId'])):
                continue
            entry.update(sceneId=run['sceneId'], runId=run_id)
        device = entry['deviceId']
        if not admin and device:
            if device not in access:
                row = store.find_device(db, house, device)
                access[device] = control.allowed(db, row, user) if row and not row['removedAt'] else {}
            if not access[device]:
                continue
        if offset:
            offset -= 1
            continue
        for key in ('requested', 'confirmed', 'previous'):
            values = json.loads(entry[key]) if entry[key] else {}
            entry[key] = {k: v for k, v in values.items() if admin or device and k in access[device]}
        result.append(entry)
        if len(result) > 50:
            break
    return {'items': result[:50], 'more': len(result) > 50}
