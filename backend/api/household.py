import time

from fastapi import APIRouter, Request

from backend.api.auth import session
from backend.core.database import transaction
from backend.models.validation import check
from backend.services import journal, learning, planning

router = APIRouter(prefix='/api/house')


@router.get('/journal')
def history(request: Request, category: str = '', actor: str = '', device: str = '', room: str = '',
            status: str = '', source: str = '', since: float | None = None, until: float | None = None, offset: int = 0):
    with transaction() as db:
        return journal.history(db, session(db, request), dict(category=category, actor=actor, device=device,
            room=room, source=source, status=status, since=since, until=until, offset=offset))


@router.get('/learning')
def suggestions(request: Request):
    with transaction() as db:
        return learning.discover(db, session(db, request, True)['houseId'])


@router.post('/learning/{key}')
def review(key: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return learning.review(db, info['houseId'], info['username'], key, payload)


@router.get('/plans')
def agenda(request: Request):
    with transaction() as db:
        return planning.agenda(db, session(db, request))


@router.post('/plans')
def create(payload: dict, request: Request):
    with transaction(True) as db:
        return planning.create(db, session(db, request), payload)


@router.patch('/plans/{key}')
def change(key: str, payload: dict, request: Request):
    with transaction(True) as db:
        return planning.change(db, session(db, request), key, payload)


@router.get('/briefing')
def briefing(request: Request):
    with transaction() as db:
        info = session(db, request)
        now = time.time()
        read = db.execute('SELECT seenAt FROM briefing_reads WHERE houseId=? AND username=?',
                          (info['houseId'], info['username'])).fetchone()
        since = read[0] if read else now - 86400
        recent = journal.history(db, info, dict(category='', actor='', room='', device='',
                                                 status='', since=since, until=now, offset=0))
        return {**recent, 'since': since, 'asOf': now, 'first': not read}


@router.post('/briefing/read')
def mark_briefing(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        cutoff = payload.get('asOf')
        check(type(cutoff) in (float, int) and 0 < cutoff <= time.time(), 'asOf', '请重新加载简报')
        db.execute('''INSERT INTO briefing_reads(houseId,username,seenAt) VALUES(?,?,?)
                      ON CONFLICT(houseId,username) DO UPDATE SET seenAt=max(seenAt, excluded.seenAt)''',
                   (info['houseId'], info['username'], cutoff))
        return {'seenAt': cutoff}
