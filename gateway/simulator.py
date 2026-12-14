"""Run with python -m gateway.simulator --station desk --port 8011."""

import argparse
import json
import os
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request as HttpRequest
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener, urlopen
from uuid import uuid4

from backend.models.validation import CATALOG, REGISTRY, Problem
from backend.services.control import values_ok

from .identity import gateway_key


def apply_values(child, values):
    child["values"].update(values)
    if "riceMode" in values:
        child["values"]["cookingStage"] = {"待机": "待机", "煮饭": "工作", "保温": "保温"}[values["riceMode"]]


class Station:
    def __init__(self, path, backend, *, host=False, gateway_id=None):
        self.path = path
        self.host = host
        self.station_ids = []
        self.house_name = None
        self.backend = backend.rstrip("/")
        # 本机模拟网关与后端直接通信，避免系统代理把回环请求转发到不可用的端口。
        self.open = (build_opener(ProxyHandler({})).open
                     if urlsplit(self.backend).hostname in ('127.0.0.1', 'localhost', '::1') else urlopen)
        self.lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.data = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.exists()
            else {"id": gateway_id or str(uuid4()), "children": []}
        )
        self.save()
        self.key = gateway_key(self.data["id"])
        self.online = True
        self.connection = None
        self.inventory_pending = True
        self.code = None
        self.held = {}
        self.routes = {}
        self.rooms = {}
        self.error = ""

    def save(self):
        draft = self.path.with_suffix(".tmp")
        draft.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        draft.replace(self.path)

    def send(self, route, **data):
        url = self.backend + "/api/gateway/" + self.data["id"] + "/" + route
        request = HttpRequest(
            url,
            json.dumps({"connection": self.connection, **data}).encode(),
            {"Content-Type": "application/json", "X-Gateway-Key": self.key},
        )
        try:
            with self.open(request, timeout=3) as response:
                return json.load(response)
        except HTTPError as e:
            detail = json.load(e)
            if route in ("poll", "inventory") and detail.get("field") == "connection":
                self.connection = None
                self.routes = {}
            raise ValueError(detail.get("message", "请求失败")) from e
        except OSError:
            self.connection = None
            self.routes = {}
            raise

    def inventory(self):
        children = [
            {k: c[k] for k in ("childId", "type", "name")}
            for c in self.data["children"]
            if c.get("online", True)
        ]
        self.send("inventory", children=children)
        self.inventory_pending = False

    def tick(self):
        if not self.online:
            return
        if not self.connection:
            self.connection = self.send("connect", simulationHost=self.host)["connection"]
            self.code = None
            self.inventory_pending = True
        if self.inventory_pending:
            self.inventory()
        batch = self.send("poll", simulationHost=self.host)
        self.house_name = batch.get("houseName")
        self.station_ids = batch.get("stations", [])
        self.routes = {r["childId"]: r for r in batch["routes"]}
        self.rooms = batch.get("rooms", {})
        if not batch.get("codeActive"):
            self.code = None
        known = {c["childId"]: c for c in self.data["children"]}
        for spec in batch.get("provision", []):
            if spec["childId"] not in known:
                self.add_child(spec["type"], spec["childId"], spec["name"])
                known[spec["childId"]] = self.data["children"][-1]
        if batch.get("provision"):
            self.save()
            self.inventory_pending = True
        if self.inventory_pending or batch.get("wantInventory"):
            self.inventory()
        for key in batch.get("snapshots", []):
            child = known.get(key) if key in self.routes else None
            if child and child["online"]:
                child["seq"] += 1
                self.save()
                self.report(child, "snapshot")
        for cmd in batch["commands"]:
            child = self.child(cmd["childId"])
            if (
                not child["online"]
                or self.routes.get(child["childId"], {}).get("mapping")
                != cmd["mapping"]
            ):
                continue
            child["deliveries"] = child.get("deliveries", 0) + 1
            self.save()
            # The receipt and physical state survive lost responses and simulator restarts.
            if child.get("silentRequest") == cmd["id"]:
                continue
            mode = child.pop("nextMode", "normal")
            if mode == "silent":
                child["silentRequest"] = cmd["id"]
                self.save()
                continue
            if mode == "reject":
                self.save()
                self.send(
                    "report",
                    **self.routes[child["childId"]],
                    source="reject",
                    commandId=cmd["id"],
                )
                continue
            receipt = child["receipts"].get(cmd["id"])
            if not receipt:
                apply_values(child, cmd["values"])
                child["seq"] += 1
                child["executions"] += 1
                receipt = dict(values=dict(child["values"]), seq=child["seq"])
                child["receipts"][cmd["id"]] = receipt
                self.save()
            self.send(
                "report",
                **self.routes[child["childId"]],
                source="receipt",
                commandId=cmd["id"],
                **receipt,
            )
        self.error = ""

    def child(self, key):
        for child in self.data["children"]:
            if child["childId"] == key:
                return child
        raise ValueError("找不到子设备")

    def add_child(self, kind, child_id=None, name=None):
        template = next(
            (t for t in CATALOG if t["id"] == kind and t["keys"]), None
        )
        if not template:
            raise ValueError("请选择电器类型")
        names = {child["name"] for child in self.data["children"]}
        number = len(self.data["children"]) + 1
        while f"{template['name']} {number}" in names:
            number += 1
        values = {}
        for k in template["keys"]:
            cap = REGISTRY[k]
            if cap["valueType"] == "boolean":
                values[k] = False
            elif cap["valueType"] == "enum":
                values[k] = cap["options"][0]
            else:
                values[k] = cap["min"]
        self.data["children"].append(
            dict(
                childId=child_id or str(uuid4()),
                type=kind,
                name=name or f"{template['name']} {number}",
                online=True,
                values=values,
                seq=0,
                deliveries=0,
                executions=0,
                receipts={},
            )
        )

    def report(self, child, source):
        self.send("report", **self.routes[child["childId"]], seq=child["seq"], values=child["values"], source=source,
                  **({"physicalSinceSnapshot": True} if source == "snapshot" and child.get("physicalPending") else {}))
        if child.pop("physicalPending", False):
            self.save()

    def act(self, payload):
        action = payload.get("action")
        if action == "disconnect":
            if self.connection:
                self.send("disconnect")
            self.online = False
            self.connection = None
            self.code = None
        elif action == "reconnect":
            self.online = True
            self.connection = None
            self.tick()
        elif action == "code":
            if not self.online:
                raise ValueError("网关离线")
            self.tick()
            self.code = self.send("code")["pairingCode"]
        elif action in ("reject-next", "silent-next"):
            self.child(payload.get("childId"))["nextMode"] = action.split("-")[0]
            self.save()
        elif action == "add":
            kind = payload.get("type", "lamp")
            self.add_child(kind)
            self.save()
            if self.online:
                self.tick()
                self.inventory()
        elif action == "delete":
            child = self.child(payload.get("childId"))
            children = self.data["children"]
            index = children.index(child)
            children.pop(index)
            try:
                self.save()
            except OSError:
                children.insert(index, child)
                raise
            self.routes.pop(child["childId"], None)
            self.held = {
                kind: packet for kind, packet in self.held.items()
                if packet["childId"] != child["childId"]
            }
            self.inventory_pending = True
        elif action in ("hold-sample", "hold-report"):
            self.tick()
            c = self.child(payload.get("childId"))
            r = self.routes.get(c["childId"])
            if not r:
                raise ValueError("先关联电器")
            kind = action.split("-")[1]
            c["seq"] += 1
            self.save()
            if kind == "sample":
                packet = dict(childId=c["childId"], connection=self.connection, sampleToken=r["sampleToken"],
                              seq=c["seq"], values=payload.get("values", {"temperature": 29}))
            else:
                packet = dict(r, connection=self.connection, seq=c["seq"],
                              values=dict(c["values"]), source="physical")
            self.held[kind] = packet
        elif action in ("release-sample", "release-report"):
            kind = action.split("-")[1]
            if kind not in self.held:
                raise ValueError("没有暂存的现场读数")
            self.send(kind, **self.held[kind])
        elif action in ("snapshot", "press", "physical", "child-online", "sample"):
            child = self.child(payload.get("childId"))
            if action == "child-online":
                child["online"] = not child["online"]
                self.save()
                if self.online:
                    self.inventory()
                return
            if self.online and child["online"]:
                self.tick()
            if action == "press":
                if "power" not in child["values"]:
                    raise ValueError("此电器无电源开关")
                child["values"]["power"] = not child["values"]["power"]
                child["physicalPending"] = True
            if action == "physical":
                values = payload.get("values")
                caps = {key: REGISTRY[key] for key in child["values"]}
                try:
                    values_ok(caps, values, False)
                except Problem as error:
                    raise ValueError(str(error)) from error
                apply_values(child, values)
                child["physicalPending"] = True
            child["seq"] += 1
            self.save()
            if not self.online or not child["online"]:
                if action in ("press", "physical"):
                    return
                raise ValueError("网关或电器离线")
            target = self.routes.get(child["childId"])
            if not target:
                raise ValueError("请先在应用中指认本屋台账")
            if action == "sample":
                self.send(
                    "sample",
                    childId=child["childId"],
                    sampleToken=target["sampleToken"],
                    seq=child["seq"],
                    values=payload.get("values", {"temperature": 26}),
                )
            else:
                self.report(child, "snapshot" if action == "snapshot" else "physical")
        else:
            raise ValueError("未知操作")


class StationPool:
    """同一现场面板下每台网关独立保存设备和连接，切换页面不会改变后台轮询。"""

    def __init__(self, primary):
        self.primary = primary
        self.stations = {primary.data["id"]: primary}
        self.lock = threading.Lock()

    def ensure(self, gid):
        if not gid.startswith("sim-") or not gid.replace("-", "").isalnum():
            raise ValueError("无效的模拟网关编号")
        with self.lock:
            if gid not in self.stations:
                self.stations[gid] = Station(self.primary.path.with_name(gid + ".json"), self.primary.backend,
                                             gateway_id=gid)
            return self.stations[gid]

    def tick(self):
        for station in list(self.stations.values()):
            with station.lock:
                try:
                    station.tick()
                    for gid in station.station_ids:
                        self.ensure(gid)
                except (OSError, ValueError) as e:
                    station.error = str(e)


def application(station, pool=None):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse

    pool = pool or StationPool(station)
    app = FastAPI()

    def select(gid):
        if gid is None:
            return pool.primary
        if not isinstance(gid, str) or gid not in pool.stations:
            raise HTTPException(404, "找不到这台模拟网关，请刷新")
        return pool.stations[gid]

    @app.get("/", response_class=HTMLResponse)
    def panel():
        return Path(__file__).with_name("panel.html").read_text(encoding="utf-8")

    @app.get("/assets/{name}", include_in_schema=False)
    def style(name: str):
        if name not in ("surface.css", "services.css"):
            raise HTTPException(404)
        directory = Path(__file__).resolve().parents[1] / "演示demo"
        return FileResponse(directory / name, media_type="text/css")

    @app.get("/status")
    def status(gateway: str | None = None):
        station = select(gateway)
        with station.lock:
            return dict(
                id=station.data["id"],
                houseName=station.house_name,
                canCreate=pool.primary.host,
                stations=[{"id": s.data["id"], "houseName": s.house_name} for s in list(pool.stations.values())],
                children=[dict(child, room=station.rooms.get(child["childId"]))
                          for child in station.data["children"]],
                online=station.online,
                connected=bool(station.connection),
                pairingCode=station.code,
                error=station.error,
            )

    @app.get("/catalog")
    def catalog():
        return {"types": [entry for entry in CATALOG if entry["keys"]], "capabilities": REGISTRY}

    @app.post("/action")
    def action(payload: dict, request: Request):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403)
        station = select(payload.get("gateway"))
        with station.lock:
            try:
                if payload.get("action") == "new-station":
                    with pool.primary.lock:
                        gid = pool.primary.send("spare")["id"]
                    spare = pool.ensure(gid)
                    with spare.lock:
                        spare.act({"action": "code"})
                    return {"ok": True, "id": gid}
                station.act(payload)
            except (ValueError, OSError) as e:
                raise HTTPException(409, str(e)) from e
            return {"ok": True}

    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--station", default="home")
    args = parser.parse_args()
    folder = Path(
        os.environ.get(
            "SMART_HOME_GATEWAY_CONFIG",
            Path(__file__).resolve().parents[1] / "data" / "gateways",
        )
    )
    if not args.station.replace("-", "").replace("_", "").isalnum():
        parser.error("invalid station name")
    station = Station(folder / (args.station + ".json"), args.backend, host=args.station == "home")
    pool = StationPool(station)

    def work():
        while True:
            pool.tick()
            time.sleep(0.5)

    threading.Thread(target=work, daemon=True).start()
    uvicorn.run(
        application(station, pool), host=args.host, port=args.port, access_log=False
    )


if __name__ == "__main__":
    main()
