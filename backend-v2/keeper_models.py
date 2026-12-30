"""Opt-in chat providers. No credentials in SQLite, snapshots or exported homes."""
import json
import os
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from time import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request as HttpRequest, build_opener

from fastapi import APIRouter, Request
from pydantic import Field, SecretStr

from accounts import access, token
from base import Input, require
from db import transaction

router = APIRouter(prefix="/api/homes/{home}/housekeeper")
# Do not accept arbitrary target URLs from a browser.
providers = {
    "OpenAI": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "DeepSeek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "通义千问": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "Ollama": ("http://127.0.0.1:11434/v1", "qwen3:4b"),
}


class Settings(Input):
    provider: str
    model: str = Field(default="", max_length=128)
    key: SecretStr = SecretStr("")


@dataclass(frozen=True)
class Profile:
    provider: str
    model: str
    key: str = field(repr=False)


active: ContextVar[Profile | None] = ContextVar("chat_profile", default=None)
_sessions = {}
_lock = Lock()


def forget(session):
    with _lock:
        for scope in list(_sessions):
            if scope[0] == session:
                del _sessions[scope]


def get_profile(request, home):
    if request is None:
        return None
    with _lock:
        now = time()
        for scope, (expires, _) in list(_sessions.items()):
            if expires <= now:
                del _sessions[scope]
        return _sessions.get((token(request), home), (0, None))[1]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def complete(profile, messages, limit, temperature, timeout):
    payload = dict(model=profile.model, messages=messages, stream=False,
                   max_tokens=max(limit, 128), temperature=temperature)
    headers = {"Content-Type": "application/json"}
    if profile.key:
        headers["Authorization"] = "Bearer " + profile.key
    url = providers[profile.provider][0] + "/chat/completions"
    req = HttpRequest(url, json.dumps(payload, ensure_ascii=False).encode(), headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        choice = json.loads(response.read(1_048_576))["choices"][0]
    text = choice["message"]["content"]
    if not isinstance(text, str) or not text.strip() or choice.get("finish_reason") == "length":
        raise ValueError("invalid reply")
    return text.strip()


def status(profile):
    return dict(provider=profile.provider if profile else "default",
                model=profile.model if profile else "",
                builtin=os.getenv("QI_LOCAL_AI") == "1",
                defaults={name: model for name, (_, model) in providers.items()})


@router.get("/model")
def settings(request: Request, home: str):
    with transaction(False) as db:
        access(db, request, home)
    return status(get_profile(request, home))


@router.post("/model")
def configure(request: Request, home: str, data: Settings):
    session = token(request)
    with transaction(False) as db:
        access(db, request, home)
    profile = None
    if data.provider != "default":
        require(data.provider in providers, "请选择模型服务")
        key = data.key.get_secret_value().strip()
        if data.provider == "Ollama":
            key = ""
        else:
            require(0 < len(key) <= 1024 and key.isascii() and key.isprintable() and " " not in key,
                    "请检查 API Key")
        profile = Profile(data.provider, data.model or providers[data.provider][1], key)
        try:
            complete(profile, [{"role":"user","content":"只回复 OK"}], 8, 0, 20)
        except HTTPError as exc:
            require(False, {401:"API Key 无效",403:"没有模型访问权限",402:"账户余额不足",
                            429:"请求过多或额度不足"}.get(exc.code, "请检查模型名称或服务状态"), 400)
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            require(False, "模型连接失败，请检查网络和模型服务", 400)
    with transaction(False) as db:
        access(db, request, home)
        expires = db.one("SELECT expires FROM sessions WHERE token=?", session)["expires"]
        with _lock:
            if profile:
                _sessions[session, home] = (expires, profile)
            else:
                _sessions.pop((session, home), None)
    return status(profile)
