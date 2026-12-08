"""Install project-local dependencies when needed, build React and serve on Windows."""

import hashlib
import os
import shutil
import socket
import subprocess
import sys
import time
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
FRONT = ROOT / "frontend"


def changed(path, stamp):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text() == digest:
        return None
    return digest


def serve(python):
    web_port = int(os.environ.get("SMART_HOME_PORT", "8000"))
    gateway_port = int(os.environ.get("SMART_HOME_GATEWAY_PORT", "8011"))
    if web_port == gateway_port:
        sys.exit("Web and gateway need different ports.")
    # Check both ports before the simulator opens its persistent station.
    for port in (web_port, gateway_port):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as error:
                sys.exit(f"Cannot open local port {port}: {error}")
    web_url = f"http://127.0.0.1:{web_port}"
    gateway_url = f"http://127.0.0.1:{gateway_port}"
    children = []
    try:
        children.append(subprocess.Popen([python, "-m", "backend.main"]))
        children.append(subprocess.Popen([
            python, "-m", "gateway.simulator", "--station", "home",
            "--backend", web_url, "--port", str(gateway_port),
        ]))
        print(f"Web: {web_url}   Gateway: {gateway_url}   (Ctrl+C to stop both)", flush=True)
        while True:
            for child in children:
                status = child.poll()
                if status is not None:
                    return status
            time.sleep(0.25)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                if os.name == "nt":
                    # A Windows venv can launch Python through a redirector.
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    child.terminate()
            child.wait()


def main():
    if sys.version_info < (3, 11):
        sys.exit("Please use Python 3.11 or later.")
    os.chdir(ROOT)
    python = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.create(ENV, with_pip=True)
    requirements = ROOT / "backend/requirements.txt"
    stamp = ENV / ".home-requirements"
    digest = changed(requirements, stamp)
    if digest:
        subprocess.run([python, "-m", "ensurepip", "--upgrade"], check=True)
        subprocess.run([python, "-m", "pip", "install", "-r", requirements], check=True)
        stamp.write_text(digest)
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        sys.exit("Please install Node.js 24 LTS with npm.")
    stamp = FRONT / "node_modules/.home-lock"
    digest = changed(FRONT / "package-lock.json", stamp)
    if digest:
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONT, check=True)
        stamp.write_text(digest)
    build = [npm, "run", "build"]
    if dist := os.environ.get("SMART_HOME_FRONTEND_DIST"):
        dist = str(Path(dist).resolve())
        os.environ["SMART_HOME_FRONTEND_DIST"] = dist
        build.extend(["--", "--outDir", dist])
    subprocess.run(build, cwd=FRONT, check=True)
    return serve(python)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
