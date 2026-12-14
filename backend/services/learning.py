"""按成员划分操作片段，提取跨日重复的有序设备组合。"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import combinations
import json
import time

from backend.models import control_store as store
from backend.models.validation import check
from backend.services import control, journal, strategy

LOCAL = timezone(timedelta(hours=8))
MIN_DAYS = 3
HORIZON = 90 * 86400
WINDOW = 5 * 60


def signature(actions):
    return json.dumps([(a['deviceId'], a.get('values')) for a in actions], sort_keys=True)


def sessions(db, house, now):
    rows = db.execute("""SELECT * FROM commands WHERE houseId=? AND created>=? AND status='ok'
        AND confirmedAt IS NOT NULL AND timedOutAt IS NULL AND source IN ('manual','assistant')
        ORDER BY username,created,rowid""", (house, now - HORIZON))
    current = []
    devices = {}
    for row in rows:
        values = json.loads(row['data'])
        device = row['deviceId']
        if device not in devices:
            route = store.route(db, house, device)
            devices[device] = route['id'] if route and not control.configuration_issue(db, house, device) else None
        if devices[device] != row['mapping'] or not store.receipt_matches(row, values):
            continue
        if current and (current[0]['username'] != row['username'] or row['created'] - current[0]['created'] > WINDOW):
            yield current
            current = []
        current.append(row)
    if current:
        yield current


def discover(db, house):
    now = time.time()
    groups = defaultdict(dict)
    for batch in sessions(db, house, now):
        # 同一设备的多次调节只取各属性的最终值，设备顺序按首次操作。
        actions = {}
        for row in batch:
            actions.setdefault(row['deviceId'], {}).update(json.loads(row['data']))
        sequence = [{'deviceId': k, 'values': v} for k, v in actions.items()]
        if not 2 <= len(sequence) <= 100:
            continue
        first = batch[0]
        day = datetime.fromtimestamp(first['created'], LOCAL).date()
        groups[(first['username'], signature(sequence))][day] = first
        # 额外的零散操作不应抹掉反复出现的两台设备组合。
        if 2 < len(sequence) <= 12:
            for pair in combinations(sequence, 2):
                groups[(first['username'], signature(pair))][day] = first
    existing = {signature(json.loads(row['actions'])) for row in db.execute(
        'SELECT actions FROM scenes WHERE houseId=? AND id NOT IN (SELECT id FROM retired_scenes)', (house,))}
    reviews = {r['fingerprint']: r for r in db.execute('SELECT * FROM learned_reviews WHERE houseId=?', (house,))}
    results, covered = [], []
    qualified = defaultdict(dict)
    for (_, key), rows in groups.items():
        if len(rows) >= MIN_DAYS:
            qualified[key].update(rows)
    candidates = qualified.items()
    for key, rows in sorted(candidates, key=lambda pair: (-len(json.loads(pair[0])), -len(pair[1]))):
        actions = [{'deviceId': d, 'values': values} for d, values in json.loads(key)]
        identity = sha256(key.encode()).hexdigest()
        parts = {signature([a]) for a in actions}
        if any(parts <= larger and rows.keys() <= days for larger, days in covered):
            continue
        covered.append((parts, rows.keys()))
        review = reviews.get(identity)
        if key in existing or review and (review['decision'] != 'later' or review['at'] + 86400 > now):
            continue
        times = sorted(r['created'] for r in rows.values())
        local = [datetime.fromtimestamp(at, LOCAL) for at in times]
        minutes = sorted(t.hour * 60 + t.minute for t in local)
        middle = minutes[len(minutes) // 2]
        regular = sum(abs(m - middle) <= 45 for m in minutes) >= len(minutes) * .75
        days = sorted({t.weekday() for t in local})
        icons = {store.find_device(db, house, a['deviceId'])['icon'] for a in actions}
        name = '家庭观影' if 'tv' in icons else '清晨起居' if middle < 600 else '晚间休息' if middle >= 1080 else '日常联动'
        results.append({'id': identity, 'name': name, 'actions': actions, 'count': len(rows), 'weekdays': days,
                        'clock': f'{middle // 60:02}:{middle % 60:02}' if regular else None,
                        'evidence': [{'at': r['created'], 'user': r['username']} for _, r in sorted(rows.items(), reverse=True)[:8]]})
    return results[:20]


def review(db, house, user, key, payload):
    action = payload.get('decision')
    check(action in ('save', 'ignore', 'later'), 'decision', '请选择保存、忽略或稍后查看')
    proposal = next((p for p in discover(db, house) if p['id'] == key), None)
    check(proposal, 'scene', '建议已处理或样本已变化，请刷新', 409)
    scene_id = None
    if action == 'save':
        definition = payload.get('scene', proposal)
        check(isinstance(definition, dict), 'scene', '请填写场景')
        for scene in store.house_scenes(db, house):
            saved = store.active_scene(db, house, scene['id'])
            check(json.loads(saved['actions']) != definition.get('actions'), 'scene', '相同动作已保存', 409)
        scene_id = strategy.save_scene(db, house, user, definition)['id']
    db.execute('INSERT OR REPLACE INTO learned_reviews VALUES (?,?,?,?,?)', (house, key, action, time.time(), scene_id))
    title = {'save': '采纳并创建场景', 'ignore': '忽略场景建议', 'later': '明天再看场景建议'}[action]
    journal.record(db, house, user, 'assistant', title + ' · ' + proposal['name'], link=scene_id)
    return {'id': scene_id}
