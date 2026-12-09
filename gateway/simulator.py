"""Run with python -m gateway.simulator --station desk --port 8011."""

import argparse
import json
import os
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request as HttpRequest
from urllib.request import urlopen
from uuid import uuid4

from backend.models.validation import CATALOG, REGISTRY, Problem
from backend.services.control import values_ok

from .identity import gateway_key


def apply_values(child, values):
    child["values"].update(values)
    if "riceMode" in values:
        child["values"]["cookingStage"] = {"待机": "待机", "煮饭": "工作", "保温": "保温"}[values["riceMode"]]


class Station:
    def __init__(self, path, backend):
        self.path = path
        self.backend = backend.rstrip("/")
        self.lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.data = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.exists()
            else {"id": str(uuid4()), "children": []}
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
            with urlopen(request, timeout=3) as response:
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
            self.connection = self.send("connect")["connection"]
            self.code = None
            self.inventory_pending = True
        if self.inventory_pending:
            self.inventory()
        batch = self.send("poll")
        self.routes = {r["childId"]: r for r in batch["routes"]}
        self.rooms = batch.get("rooms", {})
        if not batch.get("codeActive"):
            self.code = None
        if batch.get("wantInventory"):
            self.inventory()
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
                    childId=str(uuid4()),
                    type=kind,
                    name=f"{template['name']} {number}",
                    online=True,
                    values=values,
                    seq=0,
                    deliveries=0,
                    executions=0,
                    receipts={},
                )
            )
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
                self.send(
                    "report",
                    **target,
                    seq=child["seq"],
                    values=child["values"],
                    source="snapshot" if action == "snapshot" else "physical",
                    **({"physicalSinceSnapshot": True} if action == "snapshot" and child.get("physicalPending") else {}),
                )
                if child.pop("physicalPending", False):
                    self.save()
        else:
            raise ValueError("未知操作")


def application(station):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse

    app = FastAPI()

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
    def status():
        with station.lock:
            return dict(
                id=station.data["id"],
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
        with station.lock:
            try:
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
    station = Station(folder / (args.station + ".json"), args.backend)

    def work():
        while True:
            with station.lock:
                try:
                    station.tick()
                except (OSError, ValueError) as e:
                    station.error = str(e)
            time.sleep(0.5)

    threading.Thread(target=work, daemon=True).start()
    uvicorn.run(
        application(station), host=args.host, port=args.port, access_log=False
    )


if __name__ == "__main__":
    main()
