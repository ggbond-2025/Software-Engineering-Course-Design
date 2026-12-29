import hashlib
import os
import secrets
from time import time

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from base import require
from db import ident, transaction

router = APIRouter(prefix="/api")
# Browsers share cookies across ports on the same host.
COOKIE = "qiju2_integration" if os.getenv("QI_INTEGRATION") == "1" else "qiju2"
LIFETIME = 604800
SAMPLES = {"admin": "HomeAdmin123", "member": "HomeMember123", "other": "OtherAdmin123"}


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()


def add_user(db, username, password):
    uid, salt = ident(), ident()
    db.execute("INSERT INTO users VALUES(?,?,?,NULL)", (uid, username, salt + "." + digest(password, salt)))
    return uid


def samples():
    with transaction() as db:
        for name, password in SAMPLES.items():
            if not db.one("SELECT id FROM users WHERE username=?", name):
                add_user(db, name, password)


def token(request):
    return request.cookies.get(COOKIE, "")


def identity(db, request):
    user = db.one("""SELECT u.id uid, u.username, s.home FROM sessions s
                     JOIN users u ON s.uid=u.id WHERE token=? AND expires>?""", token(request), time())
    require(user, "请重新登录", 401)
    return user


def memberships(db, uid):
    return db.rows("""SELECT h.id houseId,h.name,h.city,
        (SELECT count(*) FROM members WHERE home=h.id) count,
        CASE WHEN h.owner=m.uid THEN 'owner' WHEN m.admin THEN 'admin' ELSE 'member' END role
        FROM homes h JOIN members m ON m.home=h.id WHERE m.uid=? ORDER BY h.created""", uid)


def session(db, user):
    houses = memberships(db, user["uid"])
    current = next((h for h in houses if h["houseId"] == user["home"]), {})
    return dict(username=user["username"], uid=user["uid"], houses=houses,
                houseId=current.get("houseId"), role=current.get("role"))


def access(db, request, home, manage=False):
    user = identity(db, request)
    require(user["home"] == home, "家庭已切换，请刷新", 409)
    role = session(db, user)["role"]
    require(role and (not manage or role != "member"), "没有操作权限", 403)
    return dict(user, role=role)


class Credentials(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(min_length=1, max_length=128)


def authenticate(data, response, register):
    name = data.username.strip()
    require(name and name.isprintable(), "请输入有效账号")
    with transaction() as db:
        user = db.one("SELECT * FROM users WHERE username=?", name)
        if register:
            require(not user, "该账号已被注册", 409)
            require(len(data.password.strip()) >= 6, "密码至少需要 6 个字符")
            uid = add_user(db, name, data.password)
            last = None
        else:
            require(user, "账号或密码错误", 401)
            salt, check = user["password"].split(".")
            require(secrets.compare_digest(check, digest(data.password, salt)), "账号或密码错误", 401)
            uid, name, last = user["id"], user["username"], user["last_home"]
        cookie = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires<=?", (time(),))
        db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (cookie, uid, time()+LIFETIME, last))
        response.set_cookie(COOKIE, cookie, httponly=True, samesite="strict", max_age=LIFETIME)
        return session(db, dict(uid=uid, username=name, home=last))


@router.post("/register")
def register(data: Credentials, response: Response):
    return authenticate(data, response, True)


@router.post("/login")
def login(data: Credentials, response: Response):
    return authenticate(data, response, False)


@router.post("/logout")
def logout(request: Request, response: Response):
    with transaction() as db:
        db.execute("DELETE FROM sessions WHERE token=?", (token(request),))
    from keeper_models import forget
    forget(token(request))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/session")
def current(request: Request):
    with transaction(False) as db:
        return session(db, identity(db, request))
