import accounts
from db import migrate
from base import service

migrate()
accounts.samples()
app = service("家庭服务")
app.include_router(accounts.router)

import homes
app.include_router(homes.router)
app.include_router(homes.rooms.router)
app.include_router(homes.members.router)
