import hashlib
import secrets
import time

from fastapi import APIRouter, Request, Response

from backend.core.database import password_hash, transaction
from backend.models import auth_store
from backend.models.validation import check, identifier, string

router = APIRouter(prefix="/api")


def cookie_name(request):
    # 浏览器按主机共享 Cookie，端口使日常台账和验收样本可以同时登录。
    return f"house_session_{request.url.port or 80}"


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account(db, request):
    token = digest(request.cookies.get(cookie_name(request), ""))
    row = auth_store.active_session(db, token, time.time())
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
    houses = auth_store.houses(db, info["username"])
    rooms = auth_store.rooms(db, info["houseId"])
    return dict(
        **info, houses=[dict(r) for r in houses], rooms=[dict(r) for r in rooms]
    )


@router.post("/login")
def login(payload: dict, request: Request, response: Response):
    user = string(payload.get("username"), "username")
    password = string(payload.get("password"), "password")
    with transaction(True) as db:
        account = auth_store.account(db, user)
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
            not auth_store.account_exists(db, user),
            "username",
            "账号已存在",
            409,
        )
        auth_store.create_account(db, user, salt, password_hash(password, salt))
        return start_session(db, request, response, user)


def start_session(db, request, response, user):
    row = auth_store.recent_house(db, user)
    house, role = row if row else (None, None)
    token = secrets.token_urlsafe(32)
    auth_store.clear_sessions(db, time.time(), digest(request.cookies.get(cookie_name(request), "")))
    auth_store.create_session(db, digest(token), user, house, int(time.time()) + 43200)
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
    match = auth_store.role(db, house, user)
    check(match is not None, "houseId", "没有此房屋的访问权限", 403)
    auth_store.switch_house(db, house, digest(request.cookies[cookie_name(request)]))
    auth_store.remember_house(db, user, house)
    return describe(db, {"username": user, "houseId": house, "role": match[0]})


@router.post("/logout", status_code=204)
def logout(request: Request):
    with transaction(True) as db:
        auth_store.logout(db, digest(request.cookies.get(cookie_name(request), "")))
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(request))
    return response
