"""Launch the local V2 API, virtual gateway and React application."""
import os
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

from start import ROOT, V2, changed, prepare_python, local_ai_installed, start_local_ai


def main():
    os.chdir(ROOT)
    if "--integration" in sys.argv:
        # Keep previews independent even if the shell exports stable service settings.
        os.environ.update(QI_INTEGRATION="1", QI_WEB="8101", QI_API="8102", QI_SIM="8103",
                          QI_DB=str(ROOT / "data/v2/integration.sqlite3"))
    python = prepare_python()
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        sys.exit("请安装 Node.js 24 和 npm")
    stamp = V2 / "node_modules/.home-lock"
    if digest := changed(V2 / "package-lock.json", stamp):
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=V2, check=True)
        stamp.write_text(digest)
    ports = [int(os.getenv("QI_" + key, default)) for key, default in
             (("WEB", 8001), ("API", 8002), ("SIM", 8003))]
    if len(set(ports)) != 3:
        sys.exit("三个端口必须不同")
    for port in ports:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                sys.exit(f"端口 {port} 已占用。请关闭旧预览或调整 QI_WEB、QI_API、QI_SIM")
    os.environ.update(QI_LIVE="1", SMART_HOME_V2_PORT=str(ports[0]),
                      SMART_HOME_PORT=str(ports[1]), PYTHONPATH=os.pathsep.join(
                          str(ROOT / p) for p in ("backend-v2", "gateway-v2")))
    print("栖居 Phase 6 · " + ("隔离预览" if "--integration" in sys.argv else "管家集成版"), flush=True)
    children = []
    client = build_opener(ProxyHandler({}))
    model = None
    gateway = None
    try:
        # Keep inference separate from the legacy server and test databases.
        os.environ["QI_LOCAL_AI"] = "0"
        if local_ai_installed() and not os.getenv("QI_TEST_CACHE") and not os.getenv("QI_NO_AI"):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                ai_port = probe.getsockname()[1]
            try:
                model = start_local_ai(ai_port)
                os.environ.update(SMART_HOME_AI_PORT=str(ai_port), QI_LOCAL_AI="1")
                print("本地管家正在加载", ai_port, flush=True)
            except OSError:
                print("模型启动失败，使用本地规则。", flush=True)
        for port, app in [(ports[2], "simulator"), (ports[1], "api"), (ports[0], "")]:
            if app:
                cmd = [python, "-m", "uvicorn", app + ":app", "--port", str(port), "--no-access-log"]
            else:
                cmd = ["node", "node_modules/vite/bin/vite.js", "--strictPort"]
                if os.getenv("QI_TEST_CACHE"):
                    cmd.append("--bypass-lock")
            try:
                if app == "simulator":
                    with socket.socket() as probe:
                        probe.bind(("127.0.0.1", port))
                child = subprocess.Popen(cmd, cwd=ROOT if app else V2)
            except OSError as exc:
                if app != "simulator":
                    raise
                print(f"模拟网关无法启动，家庭服务将独立运行。{exc}", flush=True)
                continue
            if app == "simulator":
                gateway = child
            else:
                children.append(child)
            url = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + (6 if app == "simulator" else 30)
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    if child is gateway:
                        break
                    sys.exit(f"{app or 'Web'} 启动失败")
                try:
                    with client.open(url + ("/health" if app else "/"), timeout=1):
                        print(app or "Web", url, flush=True)
                        break
                except OSError:
                    time.sleep(.2)
            else:
                if child is gateway:
                    print("模拟网关尚未就绪，家庭服务将独立运行。", flush=True)
                    continue
                sys.exit(f"{url} 启动超时")
        while all(c.poll() is None for c in children):
            if gateway and gateway.poll() is not None:
                print("模拟网关已停止，家庭服务仍可用。", flush=True)
                gateway = None
            time.sleep(.5)
        sys.exit("子服务已停止")
    finally:
        if gateway is not None:
            children.insert(0, gateway)
        if model is not None:
            children.append(model)
        for c in reversed(children):
            if c.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(c.pid)])
                else:
                    c.terminate()
            c.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
