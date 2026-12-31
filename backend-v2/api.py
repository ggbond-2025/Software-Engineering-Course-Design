import floors
import asyncio
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from fastapi import HTTPException, WebSocket, WebSocketDisconnect
import automation
import engine
import accounts
import homes
import housekeeper
import keeper_models
import keeper_state
import keeper_learning
import scene_usage
import packages
from db import migrate, transaction
from station import expire
from base import service


def sweep():
    with transaction() as db:
        expire(db)
        engine.advance(db)


async def clock():
    while True:
        await asyncio.sleep(.5)
        await asyncio.to_thread(sweep)


@asynccontextmanager
async def lifespan(app):
    migrate()
    accounts.samples()
    packages.seed_demo()
    tasks = [asyncio.create_task(clock()),asyncio.create_task(scene_usage.worker())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


app = service("家庭服务", lifespan)
app.include_router(keeper_models.router)
app.include_router(keeper_state.router)
app.include_router(keeper_learning.router)
for module in (floors, automation, accounts, homes, homes.rooms, homes.members, homes.devices, homes.permissions, packages, housekeeper):
    app.include_router(module.router)


def read_state(ws):
    with transaction(False) as db:
        return homes.snapshot(db, ws)


@app.websocket("/ws/state")
async def stream(ws: WebSocket):
    origin = ws.headers.get("origin")
    if origin and urlsplit(origin).netloc != ws.headers["host"]:
        return await ws.close(1008)
    await ws.accept()
    last = None
    try:
        while True:
            data = await asyncio.to_thread(read_state, ws)
            if last != data:
                await ws.send_json(data)
                last = data
            try:
                await asyncio.wait_for(ws.receive_text(), .3)
            except asyncio.TimeoutError:
                pass
    except HTTPException:
        await ws.close(1008)
    except WebSocketDisconnect:
        pass
