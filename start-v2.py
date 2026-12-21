"""Launch the local V2 API, virtual gateway and React application."""
import os
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

from start import ROOT, V2, changed, prepare_python


def main():
    os.chdir(ROOT)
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
    children = []
    client = build_opener(ProxyHandler({}))
    try:
        for port, app in zip(ports[1:] + ports[:1], ["api", "simulator", ""]):
            if app:
                cmd = [python, "-m", "uvicorn", app + ":app", "--port", str(port), "--no-access-log"]
            else:
                cmd = ["node", "node_modules/vite/bin/vite.js", "--strictPort"]
                if os.getenv("QI_TEST_CACHE"):
                    cmd.append("--bypass-lock")
            child = subprocess.Popen(cmd, cwd=ROOT if app else V2)
            children.append(child)
            url = f"http://127.0.0.1:{port}"
            for _ in range(120):
                if child.poll() is not None:
                    sys.exit(f"{app or 'Web'} 启动失败")
                try:
                    with client.open(url + ("/health" if app else "/"), timeout=1):
                        break
                except OSError:
                    time.sleep(.2)
            else:
                sys.exit(f"{url} 启动超时")
            print(app or "Web", url, flush=True)
        while all(c.poll() is None for c in children):
            time.sleep(.5)
        sys.exit("子服务已停止")
    finally:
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
