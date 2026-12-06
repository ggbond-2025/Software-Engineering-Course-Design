import hashlib
import secrets
import time

from fastapi import APIRouter, Request, Response

from backend.core.database import password_hash, transaction
from backend.models.validation import check, identifier, string

router = APIRouter(prefix="/api")


def cookie_name(request):
    # 浏览器按主机共享 Cookie，端口使日常台账和验收样本可以同时登录。
    return f"house_session_{request.url.port or 80}"


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account(db, request):
    token = digest(request.cookies.get(cookie_name(request), ""))
    row = db.execute(
        """
        SELECT s.username,s.houseId,m.role FROM sessions s LEFT JOIN memberships m USING(username,houseId)
        WHERE token=? AND expires>?
    """,
        (token, time.time()),
    ).fetchone()
    check(row is not None, "session", "请先登录", 401)
    if row["role"] is None:
        return {"username": row["username"], "houseId": None, "role": None}
    return dict(row)


def session(db, request, manage=False):
    row = account(db, request)
    check(row["role"] is not None, "houseId", "没有当前房屋的访问权限", 403)
    expected = request.headers.get("X-Current-House")
    check(
        expected is None or expected == row["houseId"],
        "houseId",
        "当前房屋已切换，请刷新页面",
        409,
    )
    check(not manage or row["role"] == "admin", "role", "需要当前房屋的管理权限", 403)
    return dict(row)


def describe(db, info):
    houses = db.execute(
        """
        SELECT h.houseId,h.name FROM memberships m JOIN houses h USING(houseId)
        WHERE m.username=? ORDER BY h.rowid""",
        (info["username"],),
    )
    rooms = db.execute(
        "SELECT roomId,name FROM rooms WHERE houseId=? ORDER BY rowid",
        (info["houseId"],),
    )
    return dict(
        **info, houses=[dict(r) for r in houses], rooms=[dict(r) for r in rooms]
    )


@router.post("/login")
def login(payload: dict, request: Request, response: Response):
    user = string(payload.get("username"), "username")
    password = string(payload.get("password"), "password")
    with transaction(True) as db:
        account = db.execute(
            "SELECT * FROM accounts WHERE username=?", (user,)
        ).fetchone()
        check(
            account is not None
            and secrets.compare_digest(
                password_hash(password, account["salt"]), account["passwordHash"]
            ),
            "account",
            "账号或密码错误",
            401,
        )
        return start_session(db, request, response, user)


@router.post("/register", status_code=201)
def register(payload: dict, request: Request, response: Response):
    user = identifier(payload.get("username"), "username")
    password = string(payload.get("password"), "password")
    salt = secrets.token_hex(16)
    with transaction(True) as db:
        check(
            not db.execute(
                "SELECT 1 FROM accounts WHERE username=?", (user,)
            ).fetchone(),
            "username",
            "账号已存在",
            409,
        )
        db.execute(
            "INSERT INTO accounts VALUES (?,?,?)",
            (user, salt, password_hash(password, salt)),
        )
        return start_session(db, request, response, user)


def start_session(db, request, response, user):
    row = db.execute(
        """SELECT m.houseId,m.role FROM memberships m JOIN houses h USING(houseId)
        LEFT JOIN recent_houses r ON r.username=m.username AND r.houseId=m.houseId
        WHERE m.username=? ORDER BY r.houseId IS NULL,h.rowid LIMIT 1""",
        (user,),
    ).fetchone()
    house, role = row if row else (None, None)
    token = secrets.token_urlsafe(32)
    db.execute(
        "DELETE FROM sessions WHERE expires<=? OR token=?",
        (time.time(), digest(request.cookies.get(cookie_name(request), ""))),
    )
    db.execute(
        "INSERT INTO sessions VALUES (?,?,?,?)",
        (digest(token), user, house, int(time.time()) + 43200),
    )
    response.set_cookie(
        cookie_name(request), token, httponly=True, samesite="strict", max_age=43200
    )
    return describe(db, {"username": user, "houseId": house, "role": role})


@router.get("/session")
def current(request: Request):
    with transaction() as db:
        return describe(db, account(db, request))


@router.put("/session/house")
def switch_house(payload: dict, request: Request):
    with transaction(True) as db:
        info = account(db, request)
        house = string(payload.get("houseId"), "houseId")
        return select_house(db, request, info["username"], house)


def select_house(db, request, user, house):
    match = db.execute(
        "SELECT role FROM memberships WHERE houseId=? AND username=?", (house, user)
    ).fetchone()
    check(match is not None, "houseId", "没有此房屋的访问权限", 403)
    db.execute(
        "UPDATE sessions SET houseId=? WHERE token=?",
        (house, digest(request.cookies[cookie_name(request)])),
    )
    db.execute("INSERT OR REPLACE INTO recent_houses VALUES (?,?)", (user, house))
    return describe(db, {"username": user, "houseId": house, "role": match[0]})


@router.post("/logout", status_code=204)
def logout(request: Request):
    with transaction(True) as db:
        db.execute(
            "DELETE FROM sessions WHERE token=?",
            (digest(request.cookies.get(cookie_name(request), "")),),
        )
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(request))
    return response
