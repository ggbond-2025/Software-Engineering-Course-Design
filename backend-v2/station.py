"""Local gateway transport used by the two processes."""
import secrets
from time import time
from db import ident
from base import require
import json
from catalog import initial, save_state
from environment import clock

PENDING = "处理中"
TIMEOUT = 3.0


def alive(db):
    return bool(db.one("SELECT 1 FROM heartbeat WHERE seen>?", time()-2))


def make_gateway(db, home=None):
    gid = ident()
    db.execute("INSERT INTO gateways(id,home,code) VALUES(?,?,?)",
               (gid, home, None if home else secrets.token_hex(4).upper()))
    return gid


def make_light(db, gateway, name, kind="lamp"):
    require(db.one("SELECT id FROM gateways WHERE id=?", gateway), "网关不存在")
    hid = ident()
    db.execute("INSERT INTO hardware(id,gateway,name,kind) VALUES(?,?,?,?)",(hid,gateway,name,kind))
    save_state(db,hid,initial(kind))
    return hid


def linked(db, device):
    return db.one("""SELECT d.*,l.state,l.fault,l.gateway,g.online,l.power,l.brightness,l.temperature
        FROM devices d LEFT JOIN hardware l ON d.hardware=l.id LEFT JOIN gateways g ON g.id=l.gateway
        WHERE d.id=? AND d.removed=0""", device)


def reason(device, live):
    if not device or not device["hardware"]:
        return "设备已断开"
    if not live or not device["online"]:
        return "网关离线"
    if device["fault"] == "离线":
        return "设备离线"
    return ""


def log(db, device, actor, action, result="成功", request=None, payload=None):
    cur = db.execute("""INSERT INTO events(home,device,name,actor,action,result,created,request,payload,stamp)
        VALUES(?,?,?,?,?,?,?,?,?,?)""", (device["home"], device["id"], device["name"], actor,
                                       action, result, time(), request, payload,clock(db,device["home"])["stamp"]))
    return cur.lastrowid


def expire(db):
    db.execute("UPDATE events SET result='响应超时' WHERE result=? AND created<=?", (PENDING, time()-TIMEOUT))
