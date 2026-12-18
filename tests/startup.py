"""从 Windows 启动入口首绑空网关，再用 Ctrl+C 同时关闭三个服务。"""

import ctypes
import http.cookiejar
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import HTTPCookieProcessor, Request, build_opener


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def interrupt_console(pid):
    # 单独的辅助进程发送 Ctrl+C，避免中断运行验收的原终端。
    kernel = ctypes.windll.kernel32
    kernel.FreeConsole()
    if not kernel.AttachConsole(pid):
        raise ctypes.WinError()
    kernel.SetConsoleCtrlHandler(None, True)
    if not kernel.GenerateConsoleCtrlEvent(0, 0):
        raise ctypes.WinError()
    time.sleep(0.5)
    kernel.FreeConsole()


def run(folder):
    client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(url, data=None):
        body = None if data is None else json.dumps(data).encode()
        message = Request(url, body, {"Content-Type": "application/json"})
        with client.open(message, timeout=4) as response:
            return response.read()

    web_port = free_port()
    gateway_port = free_port()
    while gateway_port == web_port:
        gateway_port = free_port()
    v2_port = free_port()
    while v2_port in (web_port, gateway_port):
        v2_port = free_port()
    v2 = f"http://127.0.0.1:{v2_port}"
    web = f"http://127.0.0.1:{web_port}"
    gateway = f"http://127.0.0.1:{gateway_port}"
    env = dict(os.environ, SMART_HOME_PORT=str(web_port), SMART_HOME_V2_PORT=str(v2_port), SMART_HOME_GATEWAY_PORT=str(gateway_port),
               SMART_HOME_GATEWAY_CONFIG=folder, SMART_HOME_DB=str(Path(folder) / "check.sqlite3"))
    hidden = subprocess.STARTUPINFO()
    hidden.dwFlags = subprocess.STARTF_USESHOWWINDOW
    root = Path(__file__).resolve().parents[1]
    with (Path(folder) / "services.log").open("w+b") as log:
        process = subprocess.Popen([os.environ["ComSpec"], "/d", "/c", "start.cmd"],
                                   cwd=root, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE,
                                   startupinfo=hidden, stdin=subprocess.PIPE, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 450
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("启动入口提前退出")
                try:
                    if json.loads(request(gateway + "/status"))["connected"] and b'type="module"' in request(v2):
                        break
                except OSError:
                    pass
                time.sleep(0.25)
            else:
                raise TimeoutError("等待网关连接超时")
            assert b'type="module"' in request(web)
            request(web + "/api/register", {"username": "startup-test", "password": "startup-check"})
            request(v2 + "/api/login", {"username": "startup-test", "password": "startup-check"})
            request(v2 + "/api/logout", {})
            assert json.loads(request(web + "/api/session"))["username"] == "startup-test"
            request(gateway + "/action", {"action": "code"})
            code = json.loads(request(gateway + "/status"))["pairingCode"]
            claim = json.loads(request(web + "/api/houses/claim", {
                "name": "启动验收", "pairingCode": code, "requestId": "startup-1",
            }))
            assert claim["role"] == "admin" and claim["houseId"]
            subprocess.run([sys.executable, __file__, "--interrupt", str(process.pid)], check=True)
            process.communicate(b"Y\r\n", timeout=15)
            for port in (web_port, v2_port, gateway_port):
                with socket.socket() as sock:
                    assert sock.connect_ex(("127.0.0.1", port)) != 0, f"{port} 仍在监听"
            print("PASS start.cmd: Web, independent gateway, first binding and Ctrl+C shutdown")
        except BaseException:
            log.seek(0)
            print(log.read()[-4000:].decode("utf-8", errors="replace"))
            raise
        finally:
            if process.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False)
                process.wait(10)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--interrupt"]:
        interrupt_console(int(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(prefix="home-start-check-") as temp:
            run(temp)
