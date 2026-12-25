"""Launch the demo and run the Playwright scenarios in an isolated database."""
import os
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener
from pathlib import Path

root = Path(__file__).resolve().parents[2]
client = build_opener(ProxyHandler({}))
with tempfile.TemporaryDirectory(prefix="test-v2") as tmp:
    env = dict(os.environ, QI_TEST_CACHE=tmp+"/vite", QI_DB=tmp+"/test.sqlite", QI_WEB="19431", QI_API="19432", QI_SIM="19433")
    server = subprocess.Popen([sys.executable, "start-v2.py"], env=env, cwd=root)
    try:
        for _ in range(100):
            if server.poll() is not None:
                sys.exit("launcher failed")
            try:
                with client.open("http://127.0.0.1:19431/", timeout=1):
                    break
            except OSError:
                time.sleep(.2)
        else:
            sys.exit("launcher timeout")
        for script in (["floor"] if "--floor" in sys.argv else ["browser", "floor"]):
            subprocess.run(["node",f"tests/v2/{script}.mjs"], cwd=root, env=env, check=True)
    finally:
        if server.poll() is None:
            import signal
            server.send_signal(signal.SIGINT)
            server.wait(timeout=15)
