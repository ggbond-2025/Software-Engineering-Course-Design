"""Install project-local dependencies when needed, build React and serve on Windows."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import venv
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
FRONT = ROOT / "frontend"
V2 = ROOT / "frontend-v2"
LOCAL_AI = ROOT / ".local-ai"


def changed(path, stamp):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text() == digest:
        return None
    return digest


def python_works(python, code):
    try:
        return subprocess.run([python, "-I", "-c", code], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def prepare_python():
    python = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    # On Windows the launcher can still exist after its base interpreter was removed.
    if not python_works(python, "import sys; sys.exit(sys.version_info < (3, 11) or sys.prefix == sys.base_prefix)"):
        print(f"Preparing project Python with {sys.executable} ...", flush=True)
        venv.create(ENV, with_pip=False, clear=False)
    requirements = ROOT / "backend/requirements.txt"
    stamp = ENV / ".home-requirements"
    digest = changed(requirements, stamp)
    if digest or not python_works(python, "import fastapi, uvicorn, websockets"):
        subprocess.run([python, "-m", "ensurepip", "--upgrade"], check=True)
        install = [python, "-m", "pip", "install", "-r", requirements]
        if not digest:
            install.append("--force-reinstall")
        subprocess.run(install, check=True)
        stamp.write_text(hashlib.sha256(requirements.read_bytes()).hexdigest())
    return python


MODEL_FILE = LOCAL_AI / "qwen3-4b-instruct.gguf"
INFERENCE = LOCAL_AI / "runtime" / ("llama-server.exe" if os.name == "nt" else "llama-server")


def local_ai_installed():
    return MODEL_FILE.is_file() and INFERENCE.is_file()


def start_local_ai(ai_port):
    return subprocess.Popen(
        [str(INFERENCE), "--model", str(MODEL_FILE), "--alias", "housekeeper-local",
         "--host", "127.0.0.1", "--port", str(ai_port), "--ctx-size", "4096",
         "--gpu-layers", "99", "--parallel", "1", "--reasoning", "off",
         "--reasoning-budget", "0",
         "--no-webui", "--offline", "--log-disable"],
        cwd=LOCAL_AI / "runtime",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )


def serve(python, legacy_only=False):
    web_port = int(os.environ.get("SMART_HOME_PORT", "8000"))
    gateway_port = int(os.environ.get("SMART_HOME_GATEWAY_PORT", "8011"))
    v2_port = int(os.environ.get("SMART_HOME_V2_PORT", "8001"))
    ai_port = int(os.environ.get("SMART_HOME_AI_PORT", "8012"))
    ai_enabled = local_ai_installed()
    ports = [web_port, gateway_port]
    if not legacy_only:
        ports.append(v2_port)
    if ai_enabled:
        ports.append(ai_port)
    if len(set(ports)) != len(ports):
        sys.exit("Web, gateway, V2 preview and local AI need distinct ports when enabled.")
    # Check all ports before the simulator opens its persistent station.
    for port in ports:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as error:
                sys.exit(f"Cannot open local port {port}: {error}")
    web_url = f"http://127.0.0.1:{web_port}"
    gateway_url = f"http://127.0.0.1:{gateway_port}"
    v2_url = f"http://127.0.0.1:{v2_port}"
    children = []
    try:
        if ai_enabled:
            children.append(start_local_ai(ai_port))
        else:
            print("Local AI model not installed; the housekeeper will use its private rule-based fallback.",
                  flush=True)
        children.append(subprocess.Popen([python, "-m", "backend.main"]))
        children.append(subprocess.Popen([
            python, "-m", "gateway.simulator", "--station", "home",
            "--backend", web_url, "--port", str(gateway_port),
        ]))
        if not legacy_only:
            children.append(subprocess.Popen([
                "node", "node_modules/vite/bin/vite.js", "preview",
            ], cwd=V2))
        client = build_opener(ProxyHandler({}))
        ready = False
        deadline = time.monotonic() + 60
        while True:
            for child in children:
                status = child.poll()
                if status is not None:
                    return status
            if not ready:
                try:
                    with client.open(gateway_url + "/status", timeout=2) as response:
                        connected = json.load(response)["connected"]
                    with client.open(web_url if legacy_only else v2_url, timeout=2) as response:
                        ready = connected and response.status == 200
                except OSError:
                    pass
                if ready:
                    preview = "" if legacy_only else f"   V2: {v2_url}"
                    local = f"   Local AI: http://127.0.0.1:{ai_port}" if ai_enabled else ""
                    print(f"Web: {web_url}{preview}   Gateway: {gateway_url}{local}   (Ctrl+C to stop all)",
                          flush=True)
                elif time.monotonic() >= deadline:
                    sys.exit("Gateway or V2 failed to start within 60 seconds.")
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
    python = prepare_python()
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        sys.exit("Please install Node.js 24 LTS with npm.")
    legacy_only = "--legacy-only" in sys.argv
    for project in ((FRONT,) if legacy_only else (FRONT, V2)):
        stamp = project / "node_modules/.home-lock"
        digest = changed(project / "package-lock.json", stamp)
        if digest:
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=project, check=True)
            stamp.write_text(digest)
    if not legacy_only:
        subprocess.run([npm, "run", "build"], cwd=V2, check=True)
    build = [npm, "run", "build"]
    if dist := os.environ.get("SMART_HOME_FRONTEND_DIST"):
        dist = str(Path(dist).resolve())
        os.environ["SMART_HOME_FRONTEND_DIST"] = dist
        build.extend(["--", "--outDir", dist])
    subprocess.run(build, cwd=FRONT, check=True)
    return serve(python, legacy_only)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
